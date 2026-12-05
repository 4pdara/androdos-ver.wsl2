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
