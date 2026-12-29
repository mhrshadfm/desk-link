# Contributing to Desk Link

Thank you for helping. Bug reports, ideas and pull requests are all welcome.

## What helps most

- Reports from **real phones**. The Android app and the Tailscale connection haven't had a full test on real devices yet.
- Problems with several screens or unusual display scaling.
- Clearer wording in the [guide](docs/GUIDE.md).

## Report a problem or share an idea

[Open an issue](https://github.com/mhrshadfm/desk-link/issues/new/choose) and say what you did, what you expected and what happened instead. A screenshot often helps. Please remove your PIN and your PC's address from texts and screenshots.

For questions, use [Discussions](https://github.com/mhrshadfm/desk-link/discussions).

## Run it from source

```powershell
git clone https://github.com/mhrshadfm/desk-link.git
cd desk-link
pip install -r requirements.txt
python pc\main.py
```

This runs the PC app from source. The README explains how to build `DeskLink.exe` and the APK.

## Test your change

Small tests cover the parts that need no phone. They don't start Desk Link or touch your mouse, keyboard or clipboard. The second line needs [Node.js](https://nodejs.org) 22 or newer.

```powershell
python -m unittest discover -s tests
node --test "tests/*.test.js"
```

They can't replace a real try. Please also try your change with a phone, or with a browser on another device at `http://<PC address>:47800`, and say in the pull request what you tried.

## Please keep

- Every connection must keep needing the PIN.
- The PC app must keep refusing addresses that aren't private or from Tailscale.
- Never commit an Android signing key.

## Send a pull request

1. Fork the repository and make a branch.
2. Keep it to one topic. For something big, open an issue first.
3. Say what changed and how you tested it.

By contributing, you agree that your work is shared under the [MIT License](LICENSE).
