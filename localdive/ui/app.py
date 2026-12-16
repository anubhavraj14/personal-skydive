"""Native macOS pill UI (AppKit). Replaces the old tkinter HUD.

Threading rule (strict): worker threads and NSEvent monitors NEVER touch
AppKit — they only put events on ui_q. An NSTimer on the main thread drains
the queue into UIState and renders. This is what keeps a slow/blocked UI from
freezing system input.

All windows are excluded from window lists via setSharingType_(None) so the
agent's screenshots don't see our own chrome (whether `screencapture` honors
sharing-type is unverified — needs Screen Recording permission to test).
"""

import math
import os
import queue
import subprocess
import threading
import time

import objc
from AppKit import (NSApp, NSApplication, NSApplicationActivationPolicyAccessory,
                    NSBackingStoreBuffered, NSButton, NSColor, NSEvent,
                    NSEventMaskKeyDown,
                    NSEventModifierFlagControl, NSEventModifierFlagOption,
                    NSFloatingWindowLevel, NSFont, NSImage, NSImageView,
                    NSMakeRect, NSObject, NSPanel, NSScreen, NSStatusWindowLevel,
                    NSTextField, NSTimer, NSVisualEffectStateActive,
                    NSVisualEffectMaterialHUDWindow, NSVisualEffectView,
                    NSWindow, NSWindowCollectionBehaviorCanJoinAllSpaces,
                    NSWindowCollectionBehaviorFullScreenAuxiliary,
                    NSWindowCollectionBehaviorStationary,
                    NSWindowSharingNone, NSWindowStyleMaskBorderless,
                    NSWindowStyleMaskNonactivatingPanel)
from Quartz import (CABasicAnimation, CAGradientLayer, CAShapeLayer,
                    CATextLayer, CGPathAddPath, CGPathCreateMutable,
                    CGPathCreateWithRoundedRect, kCAFillModeForwards)

from .. import config
from ..agent import Agent, diag
from ..voice import Recorder, transcribe
from . import state as st

PILL_W, PILL_H = 440.0, 56.0
PILL_W_CONFIRM = 520.0
PILL_BOTTOM = 90.0
PILL_RADIUS = 28.0

ACCENT = [  # violet -> blue -> cyan -> pink
    NSColor.colorWithSRGBRed_green_blue_alpha_(0x8B / 255, 0x5C / 255, 0xF6 / 255, 1),
    NSColor.colorWithSRGBRed_green_blue_alpha_(0x3B / 255, 0x82 / 255, 0xF6 / 255, 1),
    NSColor.colorWithSRGBRed_green_blue_alpha_(0x22 / 255, 0xD3 / 255, 0xEE / 255, 1),
    NSColor.colorWithSRGBRed_green_blue_alpha_(0xEC / 255, 0x48 / 255, 0x99 / 255, 1),
]
ACCENT_CG = [c.CGColor() for c in ACCENT]


def _symbol(name: str, size: float = 15.0) -> NSImage:
    img = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
    if img is not None:
        img = img.copy()
        img.setSize_((size, size))
    return img


class _Actions(NSObject):
    """Target for NSButton/setAction_. Forwards to the app on the main thread."""

    app = None

    def onMic_(self, sender):
        self.app.toggle_record()

    def onStop_(self, sender):
        self.app.stop_agent()

    def onAllow_(self, sender):
        self.app.answer_confirm(True)

    def onDeny_(self, sender):
        self.app.answer_confirm(False)

    def onText_(self, sender):
        self.app.show_entry()

    def onSubmit_(self, sender):
        self.app.submit_entry()


class App:
    def __init__(self, backend):
        self.backend = backend
        self.ui_q = queue.Queue()
        self.state = st.UIState()
        self.agent = None
        self.recorder = Recorder()
        self.speech_ready = threading.Event()
        self._confirm_event = None
        self._confirm_result = False
        self._markers = []          # (layer, expire_time)
        self._done_at = None
        self._glow_phase = 0.0

        self.app = NSApplication.sharedApplication()
        self.app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
        self.actions = _Actions.alloc().init()
        self.actions.app = self

        self.screen = NSScreen.mainScreen()
        sw = self.screen.frame().size.width
        sh = self.screen.frame().size.height
        self.screen_w, self.screen_h = sw, sh

        self._build_pill(sw, sh)
        self._build_overlay(sw, sh)
        self._setup_hotkeys()

        NSTimer.scheduledTimerWithTimeInterval_repeats_block_(
            1.0 / 30.0, True, lambda _t: self._tick())
        threading.Thread(target=self._warm_speech, daemon=True).start()

    # ---------------- windows ----------------
    def _chrome(self, win):
        win.setOpaque_(False)
        win.setBackgroundColor_(NSColor.clearColor())
        win.setSharingType_(NSWindowSharingNone)
        win.setCollectionBehavior_(
            NSWindowCollectionBehaviorCanJoinAllSpaces
            | NSWindowCollectionBehaviorFullScreenAuxiliary
            | NSWindowCollectionBehaviorStationary)

    def _build_pill(self, sw, sh):
        x = (sw - PILL_W) / 2
        self.pill = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(x, PILL_BOTTOM, PILL_W, PILL_H),
            NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel,
            NSBackingStoreBuffered, False)
        self._chrome(self.pill)
        self.pill.setFloatingPanel_(True)
        self.pill.setLevel_(NSStatusWindowLevel)
        self.pill.setMovableByWindowBackground_(True)
        self.pill.setHasShadow_(True)

        self.vev = NSVisualEffectView.alloc().initWithFrame_(
            NSMakeRect(0, 0, PILL_W, PILL_H))
        self.vev.setMaterial_(NSVisualEffectMaterialHUDWindow)
        self.vev.setState_(NSVisualEffectStateActive)
        self.vev.setWantsLayer_(True)
        self.vev.layer().setCornerRadius_(PILL_RADIUS)
        self.vev.layer().setMasksToBounds_(True)
        self.vev.layer().setBorderWidth_(1.0)
        self.vev.layer().setBorderColor_(
            NSColor.colorWithWhite_alpha_(1, 0.14).CGColor())
        # Uniform dark base under the vibrancy (also what offscreen renders show).
        self.vev.layer().setBackgroundColor_(
            NSColor.colorWithSRGBRed_green_blue_alpha_(
                0x1C / 255, 0x1C / 255, 0x22 / 255, 0.85).CGColor())
        self.pill.setContentView_(self.vev)

        # Orb (gradient circle, animated per state)
        self.orb_view = NSImageView.alloc().initWithFrame_(NSMakeRect(14, 14, 28, 28))
        self.orb_view.setWantsLayer_(True)
        self.orb_layer = CAGradientLayer.alloc().init()
        self.orb_layer.setFrame_(NSMakeRect(0, 0, 28, 28))
        self.orb_layer.setCornerRadius_(14)
        self.orb_layer.setColors_(ACCENT_CG)
        self.orb_view.layer().addSublayer_(self.orb_layer)
        self.vev.addSubview_(self.orb_view)

        # Done/error symbol overlaid on the orb
        self.orb_icon = NSImageView.alloc().initWithFrame_(NSMakeRect(14, 14, 28, 28))
        self.orb_icon.setImageScaling_(3)  # proportionally up/down
        self.orb_icon.setContentTintColor_(NSColor.whiteColor())
        self.orb_icon.setHidden_(True)
        self.vev.addSubview_(self.orb_icon)

        # Waveform bars (listening) — share the orb's spot
        self.bars = []
        for i in range(5):
            bar = CAShapeLayer.alloc().init()
            bar.setBackgroundColor_(NSColor.whiteColor().CGColor())
            self.vev.layer().addSublayer_(bar)
            self.bars.append(bar)

        # Caption + main text (single line each)
        self.label = NSTextField.alloc().initWithFrame_(
            NSMakeRect(54, 16, PILL_W - 210, 26))
        self._plain(self.label, 15.0, 1.0)
        self.caption = NSTextField.alloc().initWithFrame_(
            NSMakeRect(54, 2, PILL_W - 210, 14))
        self._plain(self.caption, 10.0, 0.62)
        for v in (self.label, self.caption):
            self.vev.addSubview_(v)

        # Invisible click target over the text area -> typed commands
        self.text_btn = self._circle_button(NSMakeRect(50, 4, PILL_W - 160, 48),
                                            None, "onText:")
        self.text_btn.setTitle_("")
        self.text_btn.setTransparent_(True)

        # Typed-command entry (hidden until text area clicked)
        self.entry = NSTextField.alloc().initWithFrame_(
            NSMakeRect(50, 8, PILL_W - 170, 40))
        self.entry.setFont_(NSFont.systemFontOfSize_(15))
        self.entry.setPlaceholderString_("Type a command, Enter to run, Esc to cancel")
        self.entry.setTarget_(self.actions)
        self.entry.setAction_(objc.selector(self.actions.onSubmit_,
                                            signature=b"v@:@"))
        self.entry.setHidden_(True)
        self.vev.addSubview_(self.entry)

        # Right icon buttons
        self.mic_btn = self._circle_button(NSMakeRect(PILL_W - 46, 12, 32, 32),
                                           "mic.fill", "onMic:")
        self.stop_btn = self._circle_button(NSMakeRect(PILL_W - 86, 12, 32, 32),
                                            "stop.fill", "onStop:")
        # Confirm buttons (hidden until needed)
        self.allow_btn = self._text_button(NSMakeRect(PILL_W - 152, 12, 68, 32),
                                           "Allow", "onAllow:", accent=True)
        self.deny_btn = self._text_button(NSMakeRect(PILL_W - 76, 12, 68, 32),
                                          "Deny", "onDeny:")
        for b in (self.allow_btn, self.deny_btn):
            b.setHidden_(True)

        self.pill.orderFrontRegardless()

    def _plain(self, field, size, alpha):
        field.setBezeled_(False)
        field.setDrawsBackground_(False)
        field.setEditable_(False)
        field.setSelectable_(False)
        field.setFont_(NSFont.systemFontOfSize_weight_(size, 0.0))
        field.setTextColor_(NSColor.colorWithWhite_alpha_(1.0, alpha))
        field.setLineBreakMode_(4)  # truncate tail
        field.setWantsLayer_(True)

    def _circle_button(self, frame, symbol, action):
        b = NSButton.alloc().initWithFrame_(frame)
        b.setTitle_("")
        b.setBordered_(False)
        b.setWantsLayer_(True)
        b.layer().setCornerRadius_(frame.size.width / 2)
        b.layer().setBackgroundColor_(NSColor.colorWithWhite_alpha_(1, 0.10).CGColor())
        if symbol:
            b.setImage_(_symbol(symbol))
            b.setImagePosition_(2)  # NSImageOnly
            b.setContentTintColor_(NSColor.colorWithWhite_alpha_(1, 0.85))
        b.setTarget_(self.actions)
        b.setAction_(objc.selector(getattr(self.actions, action.rstrip(":") + "_"),
                                   signature=b"v@:@"))
        self.vev.addSubview_(b)
        return b

    def _text_button(self, frame, title, action, accent=False):
        b = NSButton.alloc().initWithFrame_(frame)
        b.setTitle_(title)
        b.setBordered_(False)
        b.setWantsLayer_(True)
        b.layer().setCornerRadius_(14)
        b.setFont_(NSFont.systemFontOfSize_weight_(13, 0.4))
        if accent:
            b.layer().setBackgroundColor_(
                NSColor.colorWithSRGBRed_green_blue_alpha_(
                    0x7C / 255, 0x5C / 255, 0xFA / 255, 1).CGColor())
            b.setContentTintColor_(NSColor.whiteColor())
        else:
            b.layer().setBorderWidth_(1.0)
            b.layer().setBorderColor_(NSColor.colorWithWhite_alpha_(1, 0.4).CGColor())
            b.setContentTintColor_(NSColor.colorWithWhite_alpha_(1, 0.8))
        b.setTarget_(self.actions)
        b.setAction_(objc.selector(getattr(self.actions, action.rstrip(":") + "_"),
                                   signature=b"v@:@"))
        self.vev.addSubview_(b)
        return b

    def _build_overlay(self, sw, sh):
        self.overlay = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, sw, sh),
            NSWindowStyleMaskBorderless, NSBackingStoreBuffered, False)
        self._chrome(self.overlay)
        self.overlay.setLevel_(NSFloatingWindowLevel)
        self.overlay.setIgnoresMouseEvents_(True)
        self.overlay.setHasShadow_(False)
        view = NSImageView.alloc().initWithFrame_(NSMakeRect(0, 0, sw, sh))
        view.setWantsLayer_(True)
        self.overlay.setContentView_(view)
        self.overlay_layer = view.layer()

        # Edge glow: a ~24 pt soft halo + a crisp ~3 pt gradient line on top.
        def ring_mask(width):
            outer = CGPathCreateWithRoundedRect(NSMakeRect(0, 0, sw, sh), 10, 10, None)
            inner = CGPathCreateWithRoundedRect(
                NSMakeRect(width, width, sw - 2 * width, sh - 2 * width),
                10, 10, None)
            compound = CGPathCreateMutable()
            CGPathAddPath(compound, None, outer)
            CGPathAddPath(compound, None, inner)
            ring = CAShapeLayer.alloc().init()
            ring.setFillRule_("even-odd")
            ring.setPath_(compound)
            return ring

        self.glow_halo = CAGradientLayer.alloc().init()
        self.glow_halo.setFrame_(NSMakeRect(0, 0, sw, sh))
        self.glow_halo.setColors_(ACCENT_CG)
        self.glow_halo.setStartPoint_((0, 0))
        self.glow_halo.setEndPoint_((1, 1))
        self.glow_halo.setMask_(ring_mask(24))
        self.glow_halo.setOpacity_(0.0)
        self.glow_halo.setShadowColor_(ACCENT_CG[1])
        self.glow_halo.setShadowRadius_(18.0)
        self.glow_halo.setShadowOpacity_(0.9)
        self.glow_halo.setShadowOffset_((0, 0))
        self.overlay_layer.addSublayer_(self.glow_halo)

        self.glow = CAGradientLayer.alloc().init()
        self.glow.setFrame_(NSMakeRect(0, 0, sw, sh))
        self.glow.setColors_(ACCENT_CG)
        self.glow.setStartPoint_((0, 0))
        self.glow.setEndPoint_((1, 1))
        self.glow.setMask_(ring_mask(3))
        self.glow.setOpacity_(0.0)
        self.overlay_layer.addSublayer_(self.glow)
        self.overlay.orderFrontRegardless()

    # ---------------- hotkeys ----------------
    def _setup_hotkeys(self):
        if os.environ.get("LOCALDIVE_NO_HOTKEYS"):
            diag("hotkeys disabled (LOCALDIVE_NO_HOTKEYS)")
            return
        try:
            def on_key(ev):
                kc = ev.keyCode()
                flags = ev.modifierFlags()
                ctrl = flags & NSEventModifierFlagControl
                opt = flags & NSEventModifierFlagOption
                if kc == 49 and ctrl and opt:          # Ctrl+Option+Space
                    self.ui_q.put_nowait(("hotkey_record", None))
                elif kc == 53:                          # Esc
                    self.ui_q.put_nowait(("hotkey_stop", None))
            NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
                NSEventMaskKeyDown, on_key)
            NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
                NSEventMaskKeyDown, lambda ev: self._local_key(ev))
            diag("hotkeys: NSEvent monitors installed")
        except Exception as exc:
            diag(f"hotkeys unavailable: {exc}")

    def _local_key(self, ev):
        if self.entry.isHidden():
            if ev.keyCode() == 53:
                self.ui_q.put_nowait(("hotkey_stop", None))
            return ev
        if ev.keyCode() == 53:  # Esc inside entry
            self.hide_entry()
            return None
        return ev

    # ---------------- per-frame tick (main thread) ----------------
    def _tick(self):
        try:
            while True:
                kind, payload = self.ui_q.get_nowait()
                if kind == "hotkey_record":
                    self.toggle_record()
                elif kind == "hotkey_stop":
                    if self.agent is not None and self.agent.is_alive():
                        self.stop_agent()
                elif kind == "transcript":
                    if payload:
                        self.start_task(payload)
                    self.state.apply(kind, payload)
                elif kind == "marker":
                    self._show_marker(payload)
                else:
                    self.state.apply(kind, payload)
        except queue.Empty:
            pass
        self._render()

    def _render(self):
        s = self.state
        # text (crossfade)
        if self.label.stringValue() != s.text:
            self.label.setStringValue_(s.text)
            tr = CABasicAnimation.animationWithKeyPath_("opacity")
            tr.setFromValue_(0.0)
            tr.setToValue_(1.0)
            tr.setDuration_(0.18)
            self.label.layer().addAnimation_forKey_(tr, "fade")
        if self.caption.stringValue() != s.caption:
            self.caption.setStringValue_(s.caption)

        self._set_orb_mode(s.mode)
        # waveform bars only while listening: fast attack, slow decay,
        # per-bar phase offset so they don't pump in lockstep
        level = getattr(self.recorder, "level", 0.0)
        listening = (s.mode == st.LISTENING)
        t = time.time()
        for i, bar in enumerate(self.bars):
            bar.setHidden_(not listening)
            if listening:
                phase = 0.65 + 0.35 * math.sin(t * 9 + i * 1.3)
                target = 3 + min(1.0, level * 20) * 22 * phase
                if getattr(self, "_bar_h", None) is None:
                    self._bar_h = [3.0] * len(self.bars)
                h = target if target > self._bar_h[i] \
                    else self._bar_h[i] * 0.78 + target * 0.22
                self._bar_h[i] = h
                bar.setFrame_(NSMakeRect(20 + i * 6, 28 - h / 2, 3, h))
                bar.setCornerRadius_(1.5)
                bar.setBackgroundColor_(ACCENT_CG[i % len(ACCENT_CG)])
        self.orb_layer.setHidden_(listening)
        # border glow while listening
        self.vev.layer().setBorderColor_(
            ACCENT_CG[0] if listening
            else NSColor.colorWithWhite_alpha_(1, 0.14).CGColor())
        self.vev.layer().setBorderWidth_(2.0 if listening else 1.0)

        # confirm layout
        confirming = s.confirm_desc is not None
        self.allow_btn.setHidden_(not confirming)
        self.deny_btn.setHidden_(not confirming)
        self.mic_btn.setHidden_(confirming)
        self.stop_btn.setHidden_(confirming or not s.task_running)
        target_w = PILL_W_CONFIRM if confirming else PILL_W
        f = self.pill.frame()
        if abs(f.size.width - target_w) > 0.5:
            f.size.width = target_w
            f.origin.x = (self.screen_w - target_w) / 2
            self.pill.animator().setFrame_display_animate_(f, True, True)
            self.vev.setFrame_(NSMakeRect(0, 0, target_w, PILL_H))
            for b, xoff in ((self.allow_btn, -152), (self.deny_btn, -76),
                            (self.mic_btn, -46), (self.stop_btn, -86)):
                bf = b.frame()
                bf.origin.x = target_w + xoff
                b.setFrame_(bf)
            lf = self.label.frame(); lf.size.width = target_w - 240; self.label.setFrame_(lf)
            cf = self.caption.frame(); cf.size.width = target_w - 240; self.caption.setFrame_(cf)
            ef = self.entry.frame(); ef.size.width = target_w - 200; self.entry.setFrame_(ef)

        # done -> idle after 4s
        if s.mode == st.DONE:
            if self._done_at is None:
                self._done_at = time.time()
                self.orb_layer.removeAllAnimations()
                self.orb_layer.setColors_([ACCENT_CG[2], ACCENT_CG[1]])
            elif time.time() - self._done_at > 4:
                self._done_at = None
                self.state.apply("status", "Idle")
        else:
            self._done_at = None

        # screen glow while a task runs
        want_glow = s.task_running and s.mode not in (st.DONE, st.ERROR)
        for lay, target in ((self.glow, 0.95), (self.glow_halo, 0.45)):
            cur = lay.opacity()
            if want_glow and cur < target:
                lay.setOpacity_(min(target, cur + 0.06))
            elif not want_glow and cur > 0:
                lay.setOpacity_(max(0.0, cur - 0.08))
        if want_glow:
            self._glow_phase += 0.008
            n = len(ACCENT_CG)
            shift = int(self._glow_phase) % n
            colors = ACCENT_CG[shift:] + ACCENT_CG[:shift]
            self.glow.setColors_(colors)
            self.glow_halo.setColors_(colors)
            self.glow_halo.setShadowColor_(colors[0])

        # expire markers
        now = time.time()
        keep = []
        for layer, exp in self._markers:
            if now > exp:
                layer.removeFromSuperlayer()
            else:
                keep.append((layer, exp))
        self._markers = keep

    def _set_orb_mode(self, mode):
        if getattr(self, "_orb_mode", None) == mode:
            return
        self._orb_mode = mode
        lay = self.orb_layer
        self.orb_icon.setHidden_(True)
        lay.removeAllAnimations()
        lay.setColors_(ACCENT_CG)
        lay.setOpacity_(1.0)
        if mode in (st.IDLE, st.WARMING):
            a = CABasicAnimation.animationWithKeyPath_("transform.scale")
            a.setFromValue_(0.92)
            a.setToValue_(1.0)
            a.setDuration_(1.2)
            a.setAutoreverses_(True)
            a.setRepeatCount_(1e9)
            lay.addAnimation_forKey_(a, "breathe")
            if mode == st.WARMING:
                lay.setOpacity_(0.4)
        elif mode in (st.THINKING, st.PLANNING, st.TRANSCRIBING):
            a = CABasicAnimation.animationWithKeyPath_("transform.rotation.z")
            a.setFromValue_(0.0)
            a.setToValue_(math.pi * 2)
            a.setDuration_(1.2)
            a.setRepeatCount_(1e9)
            lay.addAnimation_forKey_(a, "spin")
        elif mode in (st.ACTING, st.CONFIRMING):
            a = CABasicAnimation.animationWithKeyPath_("transform.scale")
            a.setFromValue_(1.0)
            a.setToValue_(1.12)
            a.setDuration_(0.4)
            a.setAutoreverses_(True)
            a.setRepeatCount_(1e9)
            lay.addAnimation_forKey_(a, "pulse")
        elif mode == st.DONE:
            lay.setColors_([NSColor.systemGreenColor().CGColor(), ACCENT_CG[2]])
            self.orb_icon.setImage_(_symbol("checkmark", 15))
            self.orb_icon.setHidden_(False)
        elif mode == st.ERROR:
            lay.setColors_([NSColor.systemRedColor().CGColor()])
            self.orb_icon.setImage_(_symbol("exclamationmark", 15))
            self.orb_icon.setHidden_(False)
        elif mode == st.LISTENING:
            pass  # waveform bars cover the orb

        # shimmer sweep over the text while thinking/planning
        thinking = mode in (st.THINKING, st.PLANNING, st.TRANSCRIBING)
        if thinking:
            self._start_shimmer()
        elif hasattr(self, "_shimmer") and self._shimmer is not None:
            self._shimmer.removeFromSuperlayer()
            self._shimmer = None

    def _start_shimmer(self):
        if getattr(self, "_shimmer", None) is not None:
            return
        clear = NSColor.colorWithWhite_alpha_(1, 0.0).CGColor()
        band = NSColor.colorWithWhite_alpha_(1, 0.28).CGColor()
        f = self.label.frame()
        lay = CAGradientLayer.alloc().init()
        lay.setFrame_(NSMakeRect(f.origin.x, 0, 90, PILL_H))
        lay.setColors_([clear, band, clear])
        lay.setStartPoint_((0, 0.5))
        lay.setEndPoint_((1, 0.5))
        a = CABasicAnimation.animationWithKeyPath_("transform.translation.x")
        a.setFromValue_(-80)
        a.setToValue_(f.size.width + 160)
        a.setDuration_(1.6)
        a.setRepeatCount_(1e9)
        lay.addAnimation_forKey_(a, "sweep")
        self.vev.layer().addSublayer_(lay)
        self._shimmer = lay

    # ---------------- markers ----------------
    def _show_marker(self, m):
        kind = m.get("kind")
        desc = m.get("desc", "")
        if "x" in m and "y" in m:          # click-like: ring at target point
            x, y = m["x"], self.screen_h - m["y"]
            ring = CAShapeLayer.alloc().init()
            r0, r1 = 6.0, 26.0
            p = CGPathCreateWithRoundedRect(
                NSMakeRect(-r1, -r1, r1 * 2, r1 * 2), r1, r1, None)
            ring.setPath_(p)
            ring.setPosition_((x, y))
            ring.setStrokeColor_(ACCENT_CG[0])
            ring.setFillColor_(NSColor.clearColor().CGColor())
            ring.setLineWidth_(2.5)
            ring.setOpacity_(0.9)
            a = CABasicAnimation.animationWithKeyPath_("transform.scale")
            a.setFromValue_(r0 / r1)
            a.setToValue_(1.0)
            a.setDuration_(0.45)
            f = CABasicAnimation.animationWithKeyPath_("opacity")
            f.setFromValue_(0.9)
            f.setToValue_(0.0)
            f.setBeginTime_(0.2)
            f.setDuration_(0.4)
            for anim in (a, f):
                anim.setFillMode_(kCAFillModeForwards)
                anim.setRemovedOnCompletion_(False)
                ring.addAnimation_forKey_(anim, "m")
            self.overlay_layer.addSublayer_(ring)
            self._markers.append((ring, time.time() + 1.0))
            chip_x, chip_y = x + 30, y
        else:                               # chip near the pill
            chip_x = self.screen_w / 2
            chip_y = PILL_BOTTOM + PILL_H + 16
        chip = CATextLayer.alloc().init()
        chip.setString_(" " + desc[:40] + " ")
        chip.setFontSize_(11.0)
        chip.setForegroundColor_(NSColor.whiteColor().CGColor())
        chip.setBackgroundColor_(
            NSColor.colorWithWhite_alpha_(0.1, 0.85).CGColor())
        chip.setCornerRadius_(8)
        chip.setFrame_(NSMakeRect(chip_x - 60, chip_y - 10, 120, 20))
        chip.setAlignmentMode_("center")
        chip.setOpacity_(0.0)
        a = CABasicAnimation.animationWithKeyPath_("opacity")
        a.setFromValue_(0.0)
        a.setToValue_(1.0)
        a.setDuration_(0.15)
        a.setFillMode_(kCAFillModeForwards)
        a.setRemovedOnCompletion_(False)
        chip.addAnimation_forKey_(a, "in")
        self.overlay_layer.addSublayer_(chip)
        self._markers.append((chip, time.time() + 1.4))

    # ---------------- voice ----------------
    def toggle_record(self):
        if not self.recorder.recording:
            try:
                self.recorder.start()
            except Exception as exc:
                self.state.apply("error", f"Mic error: {exc}")
                return
            diag("listening started")
            self.state.apply("status", "Listening")
        else:
            self.state.apply("status", "Transcribing")
            threading.Thread(target=self._transcribe_worker,
                             daemon=True).start()

    def _transcribe_worker(self):
        audio = self.recorder.stop()
        diag(f"listening stopped ({audio.size/16000:.1f}s of audio)")
        self.speech_ready.wait()
        diag("transcribe start")
        try:
            text = transcribe(audio)
        except Exception as exc:
            text = ""
            self.ui_q.put(("error", f"transcription failed: {exc}"))
        diag(f"transcribe done: {text!r}")
        self.ui_q.put(("transcript", text))

    def _warm_speech(self):
        from .. import voice
        diag("speech model warmup start")
        try:
            voice.warmup()
        except Exception as exc:
            diag(f"speech model warmup failed: {exc}")
        self.speech_ready.set()
        diag("speech model ready")
        self.ui_q.put(("speech_ready", None))

    # ---------------- agent ----------------
    def start_task(self, task: str):
        if self.agent and self.agent.is_alive():
            return
        self.state.apply("task_started", task)
        self.agent = Agent(task, self.backend, self.ui_q, self.ask_confirm)
        self.agent.start()

    def stop_agent(self):
        if self.agent and self.agent.is_alive():
            self.agent.stop()
            self.state.apply("status", "Stopping")
        if self._confirm_event is not None:
            self._confirm_result = False
            self._confirm_event.set()

    def ask_confirm(self, description: str) -> bool:
        """Called from the agent thread; dialog shown via queue."""
        self._confirm_event = threading.Event()
        self._confirm_result = False
        self.ui_q.put(("confirm_show", description))
        subprocess.Popen(["say", f"Should I {description}?"])
        got = self._confirm_event.wait(timeout=config.CONFIRM_TIMEOUT)
        self.ui_q.put(("confirm_hide", None))
        self._confirm_event = None
        return got and self._confirm_result

    def answer_confirm(self, yes: bool):
        self._confirm_result = yes
        if self._confirm_event is not None:
            self._confirm_event.set()

    # ---------------- typed commands ----------------
    def show_entry(self):
        self.entry.setHidden_(False)
        self.label.setHidden_(True)
        self.caption.setHidden_(True)
        # Non-activating panel won't take key focus by itself.
        NSApp.activateIgnoringOtherApps_(True)
        self.pill.makeKeyAndOrderFront_(None)
        self.pill.makeFirstResponder_(self.entry)

    def hide_entry(self):
        self.entry.setStringValue_("")
        self.entry.setHidden_(True)
        self.label.setHidden_(False)
        self.caption.setHidden_(False)
        self.pill.resignKeyWindow()

    def submit_entry(self):
        text = self.entry.stringValue().strip()
        self.hide_entry()
        if text:
            self.start_task(text)

    # ---------------- run ----------------
    def run(self):
        NSApp.run()
