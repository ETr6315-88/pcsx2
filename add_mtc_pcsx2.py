#!/usr/bin/env python3
"""PCSX2のソースに「MTC (Zuiki)」デバイスを追加するパッチ (GPL-3.0+)
使い方: python add_mtc_pcsx2.py <PCSX2ソースのフォルダ>
"""
import pathlib
import sys

# Windows (cp1252) のコンソールでも日本語を出力できるようにする
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ".")
paths = {e: root / f"pcsx2/USB/usb-pad/usb-train.{e}" for e in ("h", "cpp")}
src = {e: p.read_text(encoding="utf-8") for e, p in paths.items()}
if "TRAIN_MTC" in src["cpp"]:
    sys.exit("適用済みです。")


def sub(ext, old, new):
    n = src[ext].count(old)
    if n != 1:
        sys.exit(f"適用できません。PCSX2側のコードが変わっています ({n}件): {old!r}\nファイルは変更していません。")
    src[ext] = src[ext].replace(old, new)


sub("h", "// VOK-00105 or VOK-00106 with OGCW-10001 adapter\n",
    "// VOK-00105 or VOK-00106 with OGCW-10001 adapter\n\t\tTRAIN_MTC, // SOTP-031201\n")
sub("h", "\t\tu16 prev_buttons;\n", "\t\tu16 prev_buttons;\n\t\tu8 cartridge = 0; // MTC\n")

sub("cpp", 'TRANSLATE_NOOP("USB", "Master Controller"),\n',
    'TRANSLATE_NOOP("USB", "Master Controller"),\n\t\t\tTRANSLATE_NOOP("USB", "MTC (Zuiki)"),\n')

# 割り当て項目
sub("cpp", "std::span<const InputBindingInfo> TrainDevice::Bindings(u32 subtype) const\n\t{\n\t\tswitch (subtype)\n\t\t{\n",
    "std::span<const InputBindingInfo> TrainDevice::Bindings(u32 subtype) const\n\t{\n\t\tswitch (subtype)\n\t\t{\n"
    "\t\t\tcase TRAIN_MTC:\n\t\t\t{\n\t\t\t\tstatic constexpr const InputBindingInfo bindings[] = {\n"
    + "".join(
        f'\t\t\t\t\t{{"{name}", TRANSLATE_NOOP("USB", "{label}"), nullptr, InputBindingInfo::Type::{kind}, {cid}, GenericInputBinding::{gen}}},\n'
        for name, label, kind, cid, gen in [
            ("Power", "Power", "Axis", "CID_TC_POWER", "LeftStickDown"),
            ("Brake", "Brake", "Axis", "CID_TC_BRAKE", "LeftStickUp"),
            ("ReverserUp", "Reverser Up", "Button", "CID_TC_REVERSER_UP", "R2"),
            ("ReverserDown", "Reverser Down", "Button", "CID_TC_REVERSER_DOWN", "L2"),
            ("Up", "D-Pad Up", "Button", "CID_TC_UP", "DPadUp"),
            ("Down", "D-Pad Down", "Button", "CID_TC_DOWN", "DPadDown"),
            ("Left", "D-Pad Left", "Button", "CID_TC_LEFT", "DPadLeft"),
            ("Right", "D-Pad Right", "Button", "CID_TC_RIGHT", "DPadRight"),
            ("A", "A Button", "Button", "CID_TC_A", "Square"),
            ("B", "B Button", "Button", "CID_TC_B", "Cross"),
            ("C", "C Button", "Button", "CID_TC_C", "Circle"),
            ("D", "D Button", "Button", "CID_TC_D", "Triangle"),
            ("ATS", "ATS", "Button", "CID_TC_CAMERA", "R1"),
            ("Select", "Select", "Button", "CID_TC_SELECT", "Select"),
            ("Start", "Start", "Button", "CID_TC_START", "Start"),
        ])
    + "\t\t\t\t};\n\t\t\t\treturn bindings;\n\t\t\t}\n")

# 設定項目 (カセット選択)
sub("cpp", "std::span<const SettingInfo> TrainDevice::Settings(u32 subtype) const\n\t{\n\t\tswitch (subtype)\n\t\t{\n",
    '''std::span<const SettingInfo> TrainDevice::Settings(u32 subtype) const
	{
		switch (subtype)
		{
			case TRAIN_MTC:
			{
				static constexpr const SettingInfo info[] = {
					{
						.type = SettingInfo::Type::Integer,
						.name = "mtc_cartridge",
						.display_name = TRANSLATE_NOOP("USB", "Notch cartridge"),
						.description = TRANSLATE_NOOP("USB", "0=P4/B7, 1=P4/B2-B7, 2=P5/B5, 3=P5/B7, 4=P13/B7. Reconnect the device after changing."),
						.default_value = "0",
						.min_value = "0",
						.max_value = "4",
					}
				};
				return info;
			}
''')

# Zuikiのレバー位置 -> MTCのノッチ
sub("cpp", "\tstatic void train_handle_data(USBDevice* dev, USBPacket* p)\n", '''	struct MtcCartridge
	{
		u16 vid, pid, bcd;
		u8 power, brake; // brake excludes EB
	};
	static constexpr MtcCartridge mtc_cartridges[] = {
		{0x0AE4, 0x0101, 0x0300, 4, 7}, // P4/B7
		{0x0AE4, 0x0101, 0x0400, 4, 6}, // P4/B2-B7
		{0x1C06, 0x77A7, 0x0202, 5, 5}, // P5/B5
		{0x0AE4, 0x0101, 0x0800, 5, 7}, // P5/B7
		{0x0AE4, 0x0101, 0x0A00, 13, 7}, // P13/B7
	};

	// Returns the index of the closest value (Zuiki notch positions scaled to 0-255).
	template <size_t N>
	static int mtc_nearest(const u8 (&table)[N], int value)
	{
		int best = 0;
		for (int i = 1; i < static_cast<int>(N); i++)
		{
			if (std::abs(table[i] - value) < std::abs(table[best] - value))
				best = i;
		}
		return best;
	}

	static u8 mtc_report_handle(u8 cartridge, u8 power_in, u8 brake_in, s8 reverser)
	{
		static constexpr u8 power_pos[] = {0, 63, 111, 157, 205, 255}; // N, P1-P5
		static constexpr u8 brake_pos[] = {0, 53, 81, 109, 135, 163, 191, 217, 245, 255}; // N, B1-B8, EB

		const MtcCartridge& c = mtc_cartridges[cartridge];
		int power = mtc_nearest(power_pos, power_in);
		int brake = mtc_nearest(brake_pos, brake_in);

		if (c.power == 13)
			power = (power * 13 + 2) / 5; // 0,3,5,8,10,13
		else
			power = std::min<int>(power, c.power);

		const bool emergency = (brake == 9);
		if (cartridge == 1 && brake > 1)
			brake--; // no B1: Zuiki B2 is the first brake step
		brake = std::min<int>(brake, c.brake);

		// 1 = EB, then brakes from strongest to weakest, N, power
		const int neutral = c.brake + 2;
		const int handle = emergency ? 1 : (brake > 0 ? neutral - brake : neutral + power);

		if (cartridge >= 3) // P5/B7, P13/B7: no reverser, handle uses the whole byte
			return static_cast<u8>(handle);

		static constexpr u8 train_mascon_rev[] = {0x10, 0x00, 0x20}; // back, neutral, forward
		static constexpr u8 mtc_rev[] = {0x40, 0x00, 0x80};
		return static_cast<u8>(handle | (cartridge == 2 ? train_mascon_rev : mtc_rev)[reverser]);
	}

	static void train_handle_data(USBDevice* dev, USBPacket* p)
''')

sub("cpp", "s->type < MASTER_CONTROLLER &&", "s->type != MASTER_CONTROLLER &&")

sub("cpp", "\t\t\tdefault:\n\t\t\t\tConsole.Error(\"Unhandled TrainController USB_TOKEN_IN", '''			case TRAIN_MTC:
			{
				s->UpdateHandles(0, 0); // reverser only
				const u16 b = s->data.buttons;
				const auto pressed = [b](u32 id) { return button_at(b, id) != 0; };

				u8 out[4] = {0x01, mtc_report_handle(s->cartridge, s->data.power, s->data.brake, s->reverser), 0, 0};
				out[2] = (pressed(CID_TC_CAMERA) << 0) | (pressed(CID_TC_D) << 1) | (pressed(CID_TC_A) << 2) |
				         (pressed(CID_TC_A) << 3) | (pressed(CID_TC_B) << 4) | (pressed(CID_TC_C) << 5);
				out[3] = (pressed(CID_TC_START) << 0) | (pressed(CID_TC_SELECT) << 1) | (s->data.hat_up << 2) |
				         (s->data.hat_down << 3) | (s->data.hat_left << 4) | (s->data.hat_right << 5);
				s->prev_buttons = b;
				usb_packet_copy(p, out, sizeof(out));
				break;
			}
''' + "\t\t\tdefault:\n\t\t\t\tConsole.Error(\"Unhandled TrainController USB_TOKEN_IN")

# ランプ制御命令は受け付けて無視する
sub("cpp", "int index, int length, uint8_t* data)\n\t{\n",
    "int index, int length, uint8_t* data)\n\t{\n"
    "\t\tif (USB_CONTAINER_OF(dev, TrainDeviceState, dev)->type == TRAIN_MTC && request == ((0x40 << 8) | 0x50))\n"
    "\t\t\treturn;\n\n")

# 接続時のUSB記述子
sub("cpp", "\t\t\tdefault:\n\t\t\t\tgoto fail;\n", '''			case TRAIN_MTC:
			{
				s->cartridge = static_cast<u8>(std::clamp(USB::GetConfigInt(si, port, TypeName(), "mtc_cartridge", 0), 0, 4));
				const MtcCartridge& c = mtc_cartridges[s->cartridge];

				u8 desc[sizeof(train_mascon_dev_descriptor)];
				std::memcpy(desc, train_mascon_dev_descriptor, sizeof(desc));
				const u16 ids[] = {c.vid, c.pid, c.bcd};
				for (int i = 0; i < 3; i++)
				{
					desc[8 + i * 2] = ids[i] & 0xFF;
					desc[9 + i * 2] = ids[i] >> 8;
				}

				s->desc.str = dct03_desc_strings;
				if (usb_desc_parse_dev(desc, sizeof(desc), s->desc, s->desc_dev) < 0)
					goto fail;
				if (usb_desc_parse_config(train_mascon_config_descriptor, sizeof(train_mascon_config_descriptor), s->desc_dev) < 0)
					goto fail;
				break;
			}

			default:
				goto fail;
''')

for e, p in paths.items():
    p.write_text(src[e], encoding="utf-8", newline="\n")
print("適用しました。PCSX2をビルドしてください。")
