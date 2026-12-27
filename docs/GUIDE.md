# Desk Link guide

Setup, every feature, and fixes for common problems. Back to the [README](../README.md).

## 1. On the PC

1. Unzip `Desk-Link-PC-v1.1.0.zip` to a folder you keep, such as `C:\Desk-Link`, and double-click **DeskLink.exe**. Windows SmartScreen may warn you because the app isn't signed: click **More info → Run anyway**.
2. The window shows:
   - the **address**, e.g. `192.168.1.20 : 47800`
   - a **6-digit PIN**. The phone needs it once.
3. If Windows asks about the firewall, click **Allow**.
   The Desk Link window should say *"Firewall: phones on your network are allowed ✓"*.
   If it doesn't, click **Allow in Firewall** in the Desk Link window.
4. Closing the window does **not** stop Desk Link. It keeps running in the system tray (bottom-right, near the clock).
   To stop it completely, right-click the tray icon and choose **Quit**.
5. Optional: tick **Start Desk Link when Windows starts** so it's always ready.

## 2. Install on the phone (Android 8 or newer)

1. Get `Desk-Link-v1.1.0.apk` onto the phone: download it there from the Releases page, or copy it over.
2. On the phone, open the file (**My Files → Downloads**, or tap it in the app you used).
3. Android will say the app is from an *unknown source*. Tap **Settings**, turn on **Allow from this source**, go back and tap **Install**.
4. If **Play Protect** shows a warning, tap **More details → Install anyway**. The app isn't in the Play Store, so the warning is expected.
5. Open **Desk Link** on the phone.

**Updating from an older version:** install the new APK over the old one (don't uninstall first). Update the PC app and the phone app together: phone app 1.1.0 needs PC app 1.1.0.

## 3. Connect at home

- The phone and PC are on the **same network**: phone on your home Wi-Fi, PC on the same router (cable is fine).
- The phone app searches automatically. Tap your PC, enter the PIN, and it connects.
- If no PC is found, type the address shown on the PC (e.g. `192.168.1.20`) and the PIN.
- After the first time it **connects automatically** every time you open the app.

## 4. Use it from anywhere (mobile data or another Wi-Fi)

This uses **Tailscale**, a free app that links your own devices privately. It gives the PC one fixed address that works from any network. You don't change anything on your router.

**Set up once:**

1. **PC:** in the Desk Link window, under **Use from anywhere**, click **Sign in**. Your browser opens; sign in (for example with Google). The card then shows an address starting with `100.`.
2. **Phone:** install **Tailscale** from the Play Store, open it, and sign in with the **same account**. Accept the VPN request and switch it on.
3. **Phone, still on your home Wi-Fi:** open Desk Link and connect once. It saves the PC's Tailscale address by itself.

**When you're out:** switch on Tailscale on the phone, then open Desk Link. It tries the home address and the Tailscale address and uses the one that answers. If you skipped step 3, type the `100.…` address from the PC window and the PIN.

**Good to know:**

- The PC must be on, signed in to Windows, and running Desk Link. Tick **Start Desk Link when Windows starts**.
- **Android allows one VPN at a time.** Tailscale counts as one, so another VPN on the phone switches off while Tailscale is on.
- Tailscale signs devices out after about 180 days. To stop that for the PC, open Tailscale's admin page → **Machines** → your PC → **⋯** → **Disable key expiry**. Desk Link warns you in the last 3 weeks.
- Away from home, Desk Link sends a smaller picture to save data. Change it in ⚙ → **Away from home**. How smooth it is depends mostly on your home internet's **upload** speed.

## 5. Using it

**Side bar (landscape) / bottom bar (portrait):**
- ⌨ **Keyboard**: opens the phone keyboard plus a row of PC keys: Esc, Tab, Ctrl, Alt, Shift, Win, arrows, F1–F12, Copy/Paste/Undo, Alt+Tab, and clipboard sharing between phone and PC.
- ✋ / ▭ **Mouse mode**: switches between *Touch screen* (tap exactly where you want to click) and *Trackpad* (move the pointer like a laptop touchpad).
- **App icons**: every app that is open on your PC's taskbar. **Tap** one to bring it to the front. **Hold** one to Maximize, Minimize or Close it.
- ▦ **Apps panel**: the full list with names, plus quick buttons for Start, Desktop, Task view, Files, Task Manager, Settings, volume and play/pause.
- ⚙ **Settings**: picture quality, resolution, smoothness (fps), which PC screen to show (if you have several), phone rotation, trackpad speed, and Disconnect.

**Gestures**

| | Touch screen mode | Trackpad mode |
|---|---|---|
| Click | Tap | Tap |
| Double click | Double tap | Double tap |
| Right click | Long press | Two-finger tap (or hold, then lift) |
| Drag / select | Drag with one finger | Hold, then slide |
| Scroll | Two-finger drag | Two-finger drag |
| Zoom | Pinch (tap **Fit** to zoom out) | Pinch |

## 6. "Same IP" and staying connected

- The PC is the server. The phone always connects to the PC's address, shown in the Desk Link window.
- The **Tailscale address** (`100.…`) stays the same at home and away.
- Desk Link remembers your PC by a hidden ID. **If the PC's IP address changes, the phone finds it again by itself.**
- To keep the same IP forever anyway, open your router's settings and add a **DHCP reservation** (sometimes called *Static lease*) for this PC at `192.168.1.20`.
- What keeps the connection alive:
  - the phone pings the PC every 2 seconds and reconnects by itself if anything drops (Wi-Fi blip, switching to mobile data, PC app restarted, phone woke from sleep). It usually takes a few seconds
  - the phone screen and Wi-Fi stay awake while connected
  - the PC won't go to sleep while a phone is connected (you can turn this off in the PC window)
  - the PC app keeps running in the tray when you close its window

## 7. If something doesn't work

| Problem | Fix |
|---|---|
| Can't connect away from home | Check that Tailscale is **on** on the phone, that both devices use the same Tailscale account, and that the **Use from anywhere** card on the PC says *Ready*. |
| Works at home, but not away while a VPN runs on the PC | Turn off the PC's other VPN and try again. Some VPNs block Tailscale. |
| Phone can't find or reach the PC at home | Check both are on the same network. In the PC window click **Allow in Firewall**. In Windows, set the network to *Private*: Settings → Network & internet → Ethernet → **Private network**. |
| Works without the VPN but not with it | Look in your VPN app for a setting that allows access to devices on the local network, and turn it on. |
| "Wrong PIN" | Use the PIN currently shown in the PC window. **New PIN** changes it and disconnects phones. |
| Clicks don't work in some programs (e.g. Task Manager, installers) | Those programs run as administrator. Right-click `DeskLink.exe` → **Run as administrator**. |
| Screen goes black on the phone | The PC is locked or showing a UAC (admin permission) prompt. Windows hides those screens from all screen-sharing apps. Unlock or answer it at the PC. |
| Picture is laggy | Settings → *Picture quality: Medium* or *Resolution: Data saver*. Use 5 GHz Wi-Fi if your router has it. |

**Security:** every connection needs the PIN, and 5 wrong PINs block that device for 2 minutes. Desk Link itself refuses connections that don't come from your home network or Tailscale. Through Tailscale the link is encrypted. On your home network it isn't, so only use it on a network you trust. Don't open port 47800 on your router to the internet. Protect your Tailscale account with a strong sign-in, because it opens the way to this PC.
