# תוכנית העבודה: Android בקונטיינר מעל WSL2

החלטת בעל הפרויקט מ־5 בדצמבר 2026: **שני מסלולים במקביל.**

- **מסלול המוצר (C):** קונטיינר Android בסגנון Waydroid/Lepton מעל ליבת WSL2
  שמגיעה עם Windows. המטרה היא שאפליקציות יעבדו כבר עכשיו בתאימות רחבה,
  בהתקנה פשוטה.
- **מסלול המחקר (A):** הפורט הישיר של ART/Framework ל־Windows, בלי וירטואליזציה
  (בריפו [androdos](https://github.com/4pdara/androdos), שלבים A1-A8). אם יגיע לתאימות מספקת, הוא
  יכול להחליף את הקונטיינר בעתיד.

## חוויית המשתמש (דרישת בעל הפרויקט: פשוט וחלק)

- כל אפליקציה נראית כתוכנת Windows: אייקון בתפריט התחל וחלון משלה. אין מסך בית
  של טלפון ואין חלון "אימולטור".
- לחיצה כפולה על קובץ APK מתקינה אותו.
- מערכת Android שברקע לא נראית. היא עולה כשפותחים את האפליקציה הראשונה, נסגרת
  אחרי שסוגרים את האחרונה, ותופסת זיכרון רק כשצריך.

## שילוב שני המסלולים

המנהל של AndroDos בוחר לכל אפליקציה מנוע: אפליקציה שעברה את בדיקות הפורט הישיר
רצה בו (הכי קל, בלי מערכת ברקע). כל אפליקציה אחרת רצה בקונטיינר. המשתמש לא בוחר
ולא צריך לדעת איזה מנוע רץ. כך הפורט הישיר נותן ערך מהאפליקציה הראשונה שעובדת בו.

## מה המשתמש צריך לדעת

WSL2 משתמש בשכבת וירטואליזציה קלה שמובנית ב־Windows (Virtual Machine Platform).
זה לא Hyper-V מלא, והמשתמש לא מתקין או מנהל מכונה וירטואלית. זה עובד גם ב־Windows
11 Home. המתקין שלנו מפעיל את הרכיב. בפעם הראשונה ייתכן שיידרש אתחול.

## עובדות טכניות (מקורות קהילה, טרם אומתו אצלנו)

- ליבת WSL2 הרגילה לא כוללת Binder. צריך ליבה של Microsoft עם
  `CONFIG_ANDROID_BINDER_IPC=y`, `CONFIG_ANDROID_BINDERFS=y` ו־
  `CONFIG_ANDROID_BINDER_DEVICES="binder,hwbinder,vndbinder"`.
  [wsl2-android-binder-kernel](https://github.com/wdpk/wsl2-android-binder-kernel),
  [מדריך Waydroid ב־WSL2](https://gist.github.com/onomatopellan/c5220c0efddaff69aaff77cca80b7b8e)
- ליבה מותאמת נטענת דרך `kernel=` בקובץ `.wslconfig`. ההגדרה הזו **גלובלית** לכל
  ההפצות של המשתמש ב־WSL. המתקין חייב לגבות ולהחזיר את ההגדרה הקודמת, ולהזהיר אם
  כבר מוגדרת ליבה אחרת.
- ב־WSLg דווח על חלון שנתקע בגודל 1×1, ועל בעיית רשת: netd נכשל בהגדרת BPF/xt_quota,
  ולכן Android לא מקבל default route.
  [WayDroid-Windows](https://github.com/gfnord/WayDroid-Windows)
- הרצות GitHub-hosted של Windows לא מריצות WSL2, כי אין שם nested virtualization.
  בדיקת קבלה אמיתית דורשת runner עם WSL2 או את המחשב של בעל הפרויקט.

## שלבים

| שלב | עבודה | קבלה |
| --- | --- | --- |
| C1: ליבה | בניית ליבת WSL2 של Microsoft מתג מוצמד, עם Binder/BinderFS ואפשרויות הרשת ש־Android צריך, ב־CI של Linux, עם hashes | `config` שמכיל את האפשרויות, `bzImage` ו־modules כ־artifact |
| C2: הפצה | rootfs מינימלי ל־WSL (Debian/Ubuntu) עם LXC ו־Waydroid, מיוצא כ־tar ל־`wsl --import` | ההפצה עולה, `waydroid` מותקן, binderfs מתחבר |
| C3: תמונת Android | בהתחלה תמונת Waydroid (LineageOS x86_64) עם אימות hash. בהמשך תמונה שנבנית מ־AOSP | `waydroid session start` מגיע ל־`sys.boot_completed=1` |
| C4: תצוגה וקלט | multi-window של Waydroid, כך שכל אפליקציה מוצגת כחלון Windows דרך WSLg. פתרון לבעיית ה־1×1, או compositor מקונן כ־fallback. קלט עברי | אפליקציה מוצגת כחלון, לחיצה ומקלדת עברית עובדות |
| C5: רשת ואחסון | תיקון default route, שיתוף תיקיית מסמכים, שמירת נתונים | HTTPS מתוך אפליקציה, נתונים נשמרים אחרי הפעלה מחדש |
| C6: מתאם מנוע ל-Windows | כלי `androdos-wsl` בריפו הזה (install/launch/status/uninstall) שהמנהל של AndroDos מפעיל כמנוע חיצוני, כמו המתאם ל-Gesher. מתקין APK (`waydroid app install`), יוצר קיצורים בתפריט התחל ומפעיל | התקנת Markor והפעלה מהתפריט |
| C7: מתקין | הפעלת WSL, התקנת הליבה וההפצה, גיבוי `.wslconfig`, הסרה נקייה | התקנה והסרה על Windows 11 נקי |

פתוח בשני המסלולים: אפליקציות ARM בלבד (Waydroid משתמש ב־libhoudini או
libndk_translation, שהם קנייניים ובעלי תנאי רישיון) ושירותי Google
(רישיון, או microG כהחלטה נפרדת).

## סדר עבודה

C1 ו־C2 נבנים ונבדקים ב־CI של Linux. C3 ואילך דורשים WSL2 אמיתי. עד שיהיה runner
כזה, כל טענת הצלחה מעבר ל־C2 תישאר "לא אומת".

## C1 status

`scripts/wsl-kernel-build.py` builds Microsoft's `linux-msft-wsl-6.18.64.1`
(commit locked in `wsl/kernel/kernel.lock.json`) with
`wsl/kernel/androdos-android.config`. A local config-only run confirmed the
stock config has `# CONFIG_ANDROID_BINDER_IPC is not set`, and that all
requested options survive Kconfig after adding the legacy iptables and HID
dependencies. The workflow `wsl-kernel.yml` built it in CI (run 47565451611 at `1a0516d`,
success): kernel release `6.18.64.1-microsoft-standard-WSL2+`, `bzImage`
16,212,992 bytes, SHA-256
`ab59876beb56b9a971c456a1d6ce5793a37860d88578180ddbae5b360bb9f7eb`, every
requested option present in the final config.
Booting it in WSL2 and starting a container are not yet verified.

**Docker Desktop and modules (2026-12-06).** The owner runs Docker Desktop on
WSL2. With `kernel=` set, WSL does not load Microsoft's module image, and the
build above left 751 options as `=m` that would never load, among them
`xt_addrtype`, `xt_conntrack`, `nft_compat`, `nft_ct`, `ip_set`, `ipvlan`,
`macvlan` and `dummy`, which Docker needs. The build now runs
`make mod2yesconfig` after `olddefconfig`, re-checks the fragment, and fails if
any `=m` is left or if an option in `wsl/kernel/docker-required.txt` (63
options: namespaces, cgroups, overlay, veth/bridge/vxlan/ipvlan/macvlan/dummy,
iptables legacy and nft, ipset, IPVS, vsock) is not `=y`.
`wsl-kernel-build.py --check <config>` runs the same checks on any config, and
`tests/test_wsl_kernel_config.py` covers them. `Install-AndroDos.ps1` warns
before it touches `.wslconfig` when a `docker-desktop` distro exists.
CI at `29f8c28`: `wsl-kernel.yml` run 47629339050 success (release
`6.18.64.1-microsoft-standard-WSL2+`, `bzImage` 34,010,112 bytes, SHA-256
`43cad73f958fc8def79e48ab5c08fd5c5a51a108326c5ca516122dca21a1d2c1`,
`modules: 0`, 2,745 options set, all 63 Docker options built in), and
`tests.yml` run 47629339008 success. Docker on this kernel is not yet verified
on Windows.

## Documented fallback: dedicated light VM

If the WSL2 route hits blockers it cannot solve (the custom kernel in
`.wslconfig` is global and affects the user's other WSL distros, including
Docker; WSLg display problems; GPU acceleration), the fallback is a dedicated
light VM owned by AndroDos: an open-source VMM (crosvm or QEMU) on Windows
Hypervisor Platform with an AOSP x86_64 image and gfxstream graphics. Google
Play Games for PC uses this kind of design. It runs on the same Windows
virtualization layer as WSL2, but does not touch the user's WSL setup. Switching
needs the owner's decision.

## C2 status

`scripts/wsl-rootfs-build.py` builds an Ubuntu noble minbase rootfs with
systemd, LXC, Weston and Waydroid 1.6.3 for `wsl --import`. The Waydroid
repository key must match fingerprint `7CE0331F71E0A238BB1002D70E406D181DCEE19C`
(verified against the signed `InRelease`), and the `.deb` must match its locked
SHA-256. A local build on 5 December 2026 produced 430 packages and a 313 MB
tar; a build-only proxy CA was removed from the image and checked absent.
Workflow `wsl-rootfs.yml` repeated the build in CI (run 47566370972 at
`538393f`, success): 430 packages, `rootfs_sha256`
`936089b9bf1e423de6d1c22ac6975721aea1b557e21852f02fc6cd5becf6beb4`,
313,582,954 bytes, no build CA. Package versions from the
Ubuntu archive are recorded (`packages.tsv`) but not yet pinned to a snapshot.
Import into WSL2 and container start are not yet verified.

## C3 status

`wsl/images/images.lock.json` locks the Waydroid LineageOS 20 (Android 13)
x86_64 images: system `lineage-20.0-20260927-VANILLA` and vendor
`lineage-20.0-20261022-MAINLINE` (the vendor variant for mainline kernels such
as WSL2). Size and SHA-256 are copied from the official OTA index.
`scripts/wsl-images-fetch.py` downloads both, checks size and hash, re-checks
the OTA index with `--check-ota-index`, extracts `system.img`/`vendor.img` and
writes a tar for `/usr/share/waydroid-extra/images`, so the first start can run
`waydroid init -i` without network. A local vendor-only run on 5 December 2026
matched the lock (`vendor.img` SHA-256
`c49c75c0e703bac7f1495e6db0e9232390a6539b3d732999dd601c63cb01bdd3`). Workflow
`wsl-images.yml` fetches both images in CI. Booting to
`sys.boot_completed=1` needs real WSL2 and is not verified.

## Design notes for C4-C7 (from Waydroid 1.6.3 and its LineageOS 20 sources)

Read before writing the code, not yet confirmed on WSL2:

- `waydroid session start` binds the Wayland socket only if the session user
  owns it. WSLg's runtime directory belongs to uid 1000, so the distro now has
  a session user `androdos` with uid 1000, and the session runs as its systemd
  user service. Root keeps running the container (`waydroid-container.service`).
- Persistent Android properties go into `[properties]` of
  `/var/lib/waydroid/waydroid.cfg`, then `waydroid upgrade --offline`
  regenerates `waydroid_base.prop`.
- `waydroid shell` drops the exit code of the command, so the controller calls
  `lxc-attach` itself.
- Waydroid's hwcomposer paints each window's background as a 1x1 buffer that
  `wp_viewporter` stretches. This is our hypothesis for the 1x1 window in WSLg.
  `persist.waydroid.no_background_subsurface=true` turns that buffer off.
- Waydroid sends raw evdev key codes. Android maps them with its own keyboard
  layout, not with the Windows layout. Waydroid's framework patch registers its
  keyboard as `vendor:1,product:1`. Android reads layouts for it from
  `/data/system/input-manager-state.xml` once, at boot. AOSP 13 ships
  `keyboard_layout_hebrew`. Ctrl+Space switches layouts inside Android.
- Community reports in [WayDroid-Windows](https://github.com/gfnord/WayDroid-Windows)
  (no license, so we use the reported facts and not its code):
  - Android gets no default route. It must be added through `ndc` into netd's
    table.
  - The container freezes when its window loses focus.
  - An app-error dialog brings down system_server
    (`settings put global hide_error_dialogs 1`).
  - A tmpfs on `/mnt/shared_memory` turns every WSLg window black.
  - WSL shuts the VM down about 60 seconds after the last `wsl.exe` client exits.

## C4 status

`androdos-session` (`wsl/rootfs/overlay/usr/lib/androdos/androdos_session.py`,
installed as `/usr/bin/androdos-session`) runs the display setup. It has two
modes:

- `direct` (default): Waydroid multi-window, so each app gets its own WSLg
  window. It sets `persist.waydroid.multi_windows=true`, sets
  `no_background_subsurface=true` for the 1x1 problem, and allows an optional
  fixed `persist.waydroid.width/height`.
- `nested` (fallback): one `weston --backend=wayland --shell=kiosk` window
  inside WSLg (user unit `androdos-weston.service`) that shows the full Android
  UI.

Hebrew: `setup` and `keyboard` write English (US) and Hebrew layouts for
Waydroid's keyboard. The first one is the current layout, and Ctrl+Space
switches between them. The installer adds Hebrew when it is in the Windows
language list.

Waydroid itself gets a build-time patch so that `suspend_action = none` never
freezes the container. The patch is applied only when `hardware_manager.py`
matches its locked hash. AndroDos stops the session itself after the last app
closes: `launch --wait` blocks while the app has a task, and when it ends,
`stop-if-idle` stops Android if no other launcher is waiting.

Unit tests (`tests/test_androdos_session.py`, 24 cases with a fake host) cover
the following:

- the binary-manifest parser (also checked against the real Markor 2026.10.0
  APK from F-Droid)
- `waydroid.cfg` editing
- the keyboard state merge
- the netd route fix
- the launch/close/idle cycle

The suite also passes with the distro's own Python 3.12 inside the built
rootfs. A local rootfs build on 5 December 2026 produced the following:

- 430 packages; `dnsmasq-base` and `dbus-user-session` were already pulled in
  through dependencies.
- The `androdos` user (uid 1000), linger, the overlay (6 files) and the patched
  `hardware_manager.py` (SHA-256
  `3767e772f49df0018da51b4b145667766a6dc7b10664f82506219d5dcaa3cb70`).
- `androdos-session doctor` inside the chroot passed every check that does not
  need WSL.

**Not verified:** a window in WSLg, the 1x1 fix, the nested fallback, a click,
and Hebrew typing.

CI on 5 December 2026:

- `tests.yml` passed (run 47572185186 at `0b1fde7`): the Python unit tests and
  all 18 pwsh checks.
- `wsl-rootfs.yml` with the session user and overlay passed (run 47572143107 at
  `53c96ad`):
  - 430 packages, overlay of 5 files
  - patched `hardware_manager.py` with the same SHA-256 as the local build
  - `rootfs_sha256` `71adfecc3ffba23b0262bc7f382e51ac5e692b29cae50a80631cebabcd6df087`,
    313,578,401 bytes
- `wsl-images.yml` (run 47571970337) passed.
- `wsl-kernel.yml` (run 47571970307) passed:
  - kernel release `6.18.64.1-microsoft-standard-WSL2+`, 16,212,992 bytes
  - SHA-256 `cecd02403b5d4e53f1538f55f7348dde7a4aa24cd79714dfc5f9b5bd7bd2ca27`

The kernel source and config did not change, but the bzImage hash differs from
the C1 run. The build is not reproducible bit for bit (build time and host are
embedded), so the bundle pins the hash of the exact file it ships.

## C5 status

- Network: after every boot, `post-boot` adds the eth0 connected route and the
  default route through `ndc` into netd's network and makes that network the
  default. It also hides app-error dialogs. `net-check` pings an IP address
  and a host name from inside Android.
- Shared folder: `share --windows-path` bind-mounts a Windows folder into
  Android storage as `Internal storage/Windows`, starting from the next start.
  Windows drives are mounted with uid 1000 and gid 1023 (`media_rw`) so that
  Android's media provider can write.
- Persistence: Android data lives in the distro's ext4 disk
  (`/home/androdos/.local/share/androdos/waydroid/data`). It is kept out of
  `~/.local/share/applications`, so WSLg does not add a second Start menu entry
  for each app, one that would launch as root.

**Not verified:** HTTPS from an app, the shared folder, and data surviving a
restart.

## C6 status

`windows/androdos-wsl.ps1` is called the same way as the Gesher adapter
(`powershell.exe -File androdos-wsl.ps1 install <apk>` and `<apk> --window`),
plus these commands:

- `launch <package>`, `open <apk>`, `uninstall`
- `list`, `status`, `doctor`, `stop`, `net-check`
- `display direct|nested`, `share`

An install does the following:

1. Copies the APK into Android's data.
2. Runs `pm install -r`.
3. Reads the package from the binary manifest and the label from
   `waydroid app list`.
4. Writes the Android icon as an `.ico` that wraps the PNG.
5. Creates a Start menu shortcut under `Programs\AndroDos`, which runs
   `launch <package>` hidden.

Output is one JSON object. Exit codes: 0 ok, 2 usage, 3 engine not installed,
4 failure. The pwsh tests (`tests/windows/AndroDos.Wsl.Tests.ps1`) cover:

- parsing every script, and keeping the scripts ASCII for Windows PowerShell 5.1
- `.wslconfig` editing
- the `.ico` writer
- shortcut names in Hebrew
- reading the controller's JSON

**Not verified:** Markor installed and opened from the Start menu on Windows.

## C7 status

`scripts/wsl-bundle.py` assembles the bundle. It takes the C1-C3 outputs,
checks each against its `report.json`, adds the Windows scripts, and writes
`bundle.json` with sizes and SHA-256. Workflow `wsl-bundle.yml` (manual) builds
C1-C3 in one run and uploads the bundle as the `androdos-wsl-bundle` artifact.
It has not run yet. GitHub only offers manual runs of a workflow that also
exists on the default branch, so it can run once this branch is merged. Until
then, run `wsl-bundle.py` locally on the three artifacts.

`windows/Install-AndroDos.ps1 -Bundle <dir>` runs these steps:

1. Checks WSL. When WSL is missing, it runs `wsl --install --no-distribution`
   as admin and asks for a restart.
2. Checks every bundle file.
3. Backs up `.wslconfig` and sets `kernel=`. It refuses to replace another
   custom kernel without `-Force`, and asks before it does.
4. Runs `wsl --shutdown`.
5. Imports the `AndroDos` distro.
6. Checks that `uname -r` is the AndroDos kernel.
7. Unpacks the images and runs the first boot (`setup`).

`-AssociateApk` makes a double-click on an APK install and open it.

`windows/Uninstall-AndroDos.ps1` does the following:

1. Unregisters the distro.
2. Removes the shortcuts and the association.
3. Restores `.wslconfig`: the backup is copied back only while the kernel line
   still points to AndroDos.
4. Runs `wsl --shutdown`.

**Not verified:** install and uninstall on a clean Windows 11.

## What is left (needs the owner's Windows computer)

Everything that could be built and tested on Linux is done. The steps for the
Windows computer are in [WINDOWS-TEST.md](WINDOWS-TEST.md). The first real run
decides between the `direct` and `nested` display modes, and shows whether
`ndc` gives Android working HTTPS.
