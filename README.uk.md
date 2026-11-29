# Lenovo IdeaPad Gaming 3 15ACH6 — macOS Tahoe 26.7.2 з GTX 1650

[English](README.md) | **Українська**

Ryzen 5 5600H · GTX 1650 Mobile 4 GB · 16 GB · 1080p · MediaTek MT7921 · macOS 26.7.2 (25G332) · OpenCore 1.0.8

Ноутбук без MUX: екран підключений до AMD, у GTX 1650 немає виходів на дисплей. Тут робочий стіл малює GTX 1650
(драйвер [NullMoth](https://github.com/nullmoth/nvidia-macos-driver) 3.1 з моїми патчами), а готові кадри
copy engine відеокарти пише прямо в екран AMD. Анімації плавні, на відміну від NootedRed.

## Що працює
| | |
|---|---|
| Графіка | GTX 1650 рендерить усе, 60 fps, яскравість (через AMD PWM) |
| Wi‑Fi | нативне меню, MtkWireless 1.1.3 (якщо швидкість упала — вимк./увімк. Wi‑Fi) |
| Bluetooth | MtkWireless BT: навушники, AirDrop |
| Звук | динаміки, навушники, вбудований мікрофон «Microphone (Digital)» — VoodooHDA |
| Інше | тачпад (VoodooI2C), клавіатура, камера, батарея + режим збереження Lenovo, датчики CPU, Fn+Q у статус-барі (FanMode, ⌃⌥Q з будь-якої клавіатури) |

**HDMI (частково):** працює, якщо монітор підключено **до** ввімкнення: тоді прошивка виводить картинку лише на HDMI
(екран ноутбука чорний), а macOS показує монітор як вбудований дисплей. Обмеження: режим, який обрала прошивка (перевірено:
1080p-монітор на 100 Гц працює в 1920×1080 з частотою від прошивки, не 100 Гц), без гарячого підключення (вставити/витягнути — лише з рестартом),
без другого екрана, клавіші яскравості не діють — кнопки монітора. Порт підключений до AMD iGPU, для якого немає драйвера дисплея.

**Не працює:** сон (у режимі NVIDIA екран не прокидається — сон вимкнено), DRM у Safari.

## Встановлення
Потрібно: **той самий ноутбук** (15ACH6, GTX 1650, MT7921), macOS **26.7.2 (25G332)**, яка вже завантажується через OpenCore.
Інші збірки macOS — Bluetooth-патчі MtkWireless не спрацюють.

1. `sudo bash install.sh --check` — лише перевіряє залізо (GPU, iGPU, Wi‑Fi, BT, CPU, збірку macOS).
2. `sudo bash install.sh` — бекап вашої EFI у домашню папку, нова EFI, звук, FanMode, вимкнення сну.
   - Ваш серійник/MLB/UUID з поточної EFI **зберігаються**; якщо їх нема — генеруються нові (macserial). ROM = MAC `en0`.
   - Згенерувати SMBIOS вручну: [GenSMBIOS](https://github.com/corpnewt/GenSMBIOS) (модель `MacBookPro16,2`), перевірити серійник на checkcoverage.apple.com — має бути «недійсний».
   - Якщо NullMoth ще не встановлений — ставиться режим AMD. Тоді: рестарт → встановити **NullMoth 3.1 через 1401** → `sudo bash install.sh` ще раз.
3. Рестарт.

**Якщо чорний екран:** у пікері OpenCore (пробіл) — «1401: Start once without NVIDIA driver»,
або з Windows: `mountvol S: /s` → `copy /y S:\EFI\OC\config.plist.amd S:\EFI\OC\config.plist`.

Конфіги: `config.plist` — NVIDIA (основний), `config.plist.amd` — без NVIDIA (NootedRed), `config.plist.safe` — без нових kext.

⚠️ Панель: у NVRMFB вшито EDID AUO B156HAN02.1. На ноутбуці з іншою панеллю режим NVIDIA може не показати картинку.
⚠️ Не оновлюйте macOS, поки MtkWireless і NullMoth не підтримають нову збірку.

## Що в репозиторії
- `EFI/` — OpenCore 1.0.8 без серійників.
- `nullmoth/` — пропатчені `NVRMFB` і `NVAccel` (NullMoth 3.1, локальна v13). `patches/` — патчі з поясненнями в коментарях, `tools/nm-rebuild.sh` — зібрати самому з вихідників NullMoth 3.1.
- `macos/` — VoodooHDA, FanMode (статус-бар Fn+Q), патч YogaSMC для Fn+Q (`yogasmc-1.5.3-fnq.diff`).

Головні патчі NVIDIA: proxy-голова для екрана AMD (`fb-01…fb-10`), асинхронне копіювання кадрів і P2P через copy engine (`accel-01…03`),
очікування GPU не довше 20 мс замість 100 мс (`accel-04`, без підвисань), поверхні вікон у відеопам'яті без ліміту BAR1
256 МБ, який є в усіх GTX 16 (`fb-11/12`, `accel-05/06`): з багатьма програмами робочий стіл тримає 60 fps замість ~35.
Стеля пам'яті вікон 1 ГБ (`sudo sysctl -w debug.nvrmfb_surf_cap_mb=2048` — підняти, зайнято: `debug.nvrmfb_vram_unmapped_bytes`;
`sudo sysctl -w debug.nvaccel_vm_nomap=0` — назад до вікон через BAR1).

## Подяки й ліцензії
Див. [NOTICE.md](NOTICE.md). Драйвер NVIDIA — NullMoth, PolyForm Noncommercial 1.0.0 (некомерційне використання).
