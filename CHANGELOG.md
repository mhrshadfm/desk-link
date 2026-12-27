# Changelog

## 1.1.0 — 2026-12-27

First public release.

### New Features
- **Use from anywhere:** connect from mobile data or another Wi-Fi through Tailscale. The PC window shows its status and helps with the sign-in.
- The phone tries the home and the Tailscale address together and uses the one that answers.
- Smaller pictures away from home to save data. You can turn this off.
- PCs you've used before stay in the list when you're away.

### Security
- The PC app refuses connections that don't come from a private network address or Tailscale.
- The phone checks that it reached the right PC before it sends the PIN.

### Known Limitations
- The Android app and the Tailscale connection haven't had a full test on real devices yet.
- The Windows lock screen and admin permission prompts can't be shown on the phone.
- To control apps that run as administrator, Desk Link must run as administrator too.
- No sound is sent to the phone.

## 1.0.0 — 2026-11-28 (not published)

- Live screen, touch and trackpad control, phone keyboard with PC keys, open apps bar, quick buttons, shared clipboard, automatic search and reconnecting on the home network.
