<div align="center">

<img src="docs/images/icon.png" alt="Desk Link Logo" width="110" height="110" />

# Desk Link

**Use your Windows PC from your Android phone, at home or anywhere else**  
Created & Owned by **[@mhrshadfm](https://www.instagram.com/mhrshadfm/)**

[![Windows PC App](https://img.shields.io/badge/Windows-PC_App-4285F4?style=for-the-badge&logo=windows&logoColor=white)](#installation)
[![Creator](https://img.shields.io/badge/Created_by-%40mhrshadfm-E4405F?style=for-the-badge&logo=instagram&logoColor=white)](https://www.instagram.com/mhrshadfm/)
[![Android App](https://img.shields.io/badge/Android_App-8.0_or_newer-0F9D58?style=for-the-badge&logo=android&logoColor=white)](#installation)
[![License: MIT](https://img.shields.io/badge/License-MIT-f59e0b?style=for-the-badge)](LICENSE)

<br />

<img src="docs/images/social-preview.png" alt="Desk Link by @mhrshadfm Banner" width="100%" />

</div>

---

## Overview

**Desk Link** shows your PC's screen on your phone and lets you control it by touch. The apps open on your taskbar appear as icons beside the picture, so switching between them takes one tap.

It has two parts: a **PC app** that runs quietly in the Windows tray, and an **Android app**. They talk to each other directly. Desk Link has no account, no server of its own and no tracking.

> [!NOTE]
> **This is an early release.** The PC app was tested on Windows 11, with the phone interface running in a browser on the same PC. The Android app and the Tailscale connection haven't had a full test on real devices yet. If something doesn't work, please [open an issue](https://github.com/mhrshadfm/desk-link/issues).

---

## Key Features

- **Live screen** — Only the parts of the screen that change are sent, up to 60 frames per second, with four quality levels.
- **Open apps bar** — Every app on your taskbar, with its real icon. Tap to bring it to the front, hold to maximize, minimize or close it.
- **Two ways to touch** — *Touch screen* clicks exactly where you tap. *Trackpad* moves the pointer like a laptop touchpad. Pinch to zoom, two fingers to scroll.
- **Real keyboard** — Type with your phone's keyboard, plus a row of PC keys: Esc, Ctrl, Alt, Win, arrows, F1–F12, copy, paste, Alt+Tab.
- **Quick buttons** — Start, Desktop, Task view, Files, Task Manager, volume and play/pause.
- **Shared clipboard** — Send copied text from phone to PC, or from PC to phone.
- **Works away from home** — With the free [Tailscale](https://tailscale.com/) app on both devices, Desk Link works on mobile data or any other Wi-Fi. You don't open any router ports.
- **Finds its way back** — The phone finds the PC by itself, tries the home and the Tailscale address together, and reconnects when the network changes.
- **Several screens** — Choose which monitor to show.

---

## Screenshots

<table>
  <tr>
    <th align="center" width="50%">Your PC, with the open apps beside it</th>
    <th align="center" width="50%">PC keys above the phone keyboard</th>
  </tr>
  <tr>
    <td valign="top"><img src="docs/images/remote.png" alt="PC desktop on the phone with a bar of open apps" width="100%" /></td>
    <td valign="top"><img src="docs/images/keys.png" alt="Row of PC keys such as Esc, Ctrl, Alt and Win" width="100%" /></td>
  </tr>
</table>

<p align="center">
  <img src="docs/images/connect.png" alt="Connect screen with two PCs" width="32%" />
  &nbsp;&nbsp;
  <img src="docs/images/apps.png" alt="Open apps panel with quick buttons" width="32%" />
</p>

<p align="center"><sub>The desktop in these pictures is a demo.</sub></p>

---

## Installation

### 1. PC (Windows)

1. Download **`Desk-Link-PC-v1.1.0.zip`** from [Releases](https://github.com/mhrshadfm/desk-link/releases) and unzip it to a folder you keep.
2. Double-click **`DeskLink.exe`**. The app isn't signed, so Windows SmartScreen may warn you: click **More info → Run anyway**.
3. If Windows asks about the firewall, click **Allow**.

The window shows your PC's **address** and a **6-digit PIN**.

### 2. Phone (Android 8 or newer)

1. Download **`Desk-Link-v1.1.0.apk`** from [Releases](https://github.com/mhrshadfm/desk-link/releases) on your phone and open it.
2. Allow installing from this source, then tap **Install**. Play Protect may warn you, because the app isn't in the Play Store.
3. Open Desk Link, tap your PC and enter the PIN.

No Android phone? Open `http://<PC address>:47800` in a browser on another device on the same network.

---

## Use it from anywhere

1. **PC:** in the Desk Link window, under **Use from anywhere**, click the button. It opens the Tailscale download page or the sign-in, whichever is needed.
2. **Phone:** install **Tailscale** from the Play Store and sign in with the **same account**.
3. **Connect once at home.** The phone saves the PC's Tailscale address.

When you're out, switch on Tailscale and open Desk Link. The PC must be on, signed in to Windows and running Desk Link. Android allows one VPN at a time, so another VPN on the phone switches off while Tailscale is on.

The [full guide](docs/GUIDE.md) has every gesture, all settings and fixes for common problems.

---

## Security

- Every connection needs the PIN. Five wrong PINs block that device for 2 minutes.
- The PC app refuses connections that don't come from a private network address or Tailscale.
- Through Tailscale, the connection is encrypted. **On your home network it isn't**, so only use Desk Link on a network you trust.
- Don't open port 47800 on your router to the internet.

---

## How It Works

| Part | Built with | Job |
| :--- | :--- | :--- |
| PC app | Python, aiohttp, DXGI screen capture, Tk | Captures the screen, sends changed areas as JPEG over a WebSocket, performs mouse and keyboard input |
| Phone interface | Plain HTML, CSS and JavaScript | Draws the screen, reads touches, shows open apps |
| Android app | Java, WebView | Holds the interface, finds the PC on the network, keeps screen and Wi-Fi awake |

Ports: TCP `47800` for the connection, UDP `47801` for finding the PC. Settings and logs are in `%APPDATA%\DeskLink`.

## Project Structure

```text
desk-link/
├── pc/          PC app (Python)
├── web/         Phone interface, used by the Android app and by browsers
├── android/     Android app and its build script (no Gradle)
├── tools/       Build, icon and release scripts
└── docs/        Guide and images
```

## Build It Yourself

```powershell
git clone https://github.com/mhrshadfm/desk-link.git
cd desk-link
pip install -r requirements.txt
python pc\main.py                                              # run from source
powershell -ExecutionPolicy Bypass -File tools\build_pc.ps1     # build DeskLink.exe
powershell -ExecutionPolicy Bypass -File android\build_apk.ps1  # build the APK
```

Built with Python 3.14. The APK needs a JDK and the Android SDK (build-tools and platform 34). The first APK build creates your own signing key in `android/`. Keep that key private and back it up: without it, you can't update an installed app.

---

## Contributing

Found a bug or have an idea? [CONTRIBUTING.md](CONTRIBUTING.md) explains how to report it, run the project from source and send a change.

---

## Author & License

- **Creator & Owner:** [@mhrshadfm](https://www.instagram.com/mhrshadfm/)
- **License:** [MIT License](LICENSE). Bundled libraries keep their own licenses, see [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

Desk Link is an independent project and isn't affiliated with Tailscale, Microsoft or Google.
