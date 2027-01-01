"""Check the CT1105 TvSettings layout, fragment types and HomePanelTV intents."""
from pathlib import Path
import sys
import tempfile
import unittest
from xml.etree import ElementTree


APP = Path(__file__).resolve().parents[1]
RES = APP / "res" / "xml"
sys.path.insert(0, str(APP))
import panel_layouts
ANDROID = "{http://schemas.android.com/apk/res/android}"
MAIN_LAYOUTS = ("main_prefs.xml", "main_prefs_x.xml")
NETWORK_LAYOUTS = ("network.xml", "network_x.xml")
BLUETOOTH_FRAGMENT = "com.android.tv.settings.accessories.AccessoriesFragment"
HOME_FRAGMENT = "com.android.tv.settings.vendor.ChannelsAndInputFragment"
HOME_ACTIONS = (
    ("패널 주소 설정", "PANEL_ADDRESS"),
    ("연결 상태 확인", "CONNECTION_STATUS"),
    ("실시간 데이터 새로고침", "REFRESH_PANEL"),
    ("가전 IR 리모컨", "IR_REMOTE"),
)


class DevicePreferencesTest(unittest.TestCase):
    def preference(self, layout, key):
        root = ElementTree.parse(RES / layout).getroot()
        matches = [item for item in root.iter() if item.get(ANDROID + "key") == key]
        self.assertEqual(len(matches), 1, f"{layout} must define exactly one {key} preference")
        return matches[0]

    def test_system_entry_opens_device_preferences(self):
        for layout in MAIN_LAYOUTS:
            with self.subTest(layout=layout):
                entry = self.preference(layout, "device_pref")
                self.assertEqual(entry.get(ANDROID + "fragment"),
                                 "com.android.tv.settings.device.DevicePrefFragment")

    def test_home_settings_preview_follows_network(self):
        for layout in MAIN_LAYOUTS:
            with self.subTest(layout=layout):
                general = self.preference(layout, "general_settings")
                self.assertEqual(general[0].get(ANDROID + "key"), "network")
                entry = general[1]
                self.assertEqual(entry.get(ANDROID + "key"), "ct1105_home_settings")
                self.assertEqual(entry.get(ANDROID + "title"), "홈설정")
                self.assertEqual(entry.get(ANDROID + "icon"), "@drawable/ic_home")
                self.assertEqual(entry.get(ANDROID + "fragment"), HOME_FRAGMENT)
                self.assertIsNone(entry.find("intent"))

    def test_bluetooth_is_only_in_network(self):
        for layout in MAIN_LAYOUTS:
            with self.subTest(layout=layout):
                root = ElementTree.parse(RES / layout)
                self.assertEqual(self.preference(layout, "network").get(ANDROID + "fragment"),
                                 "com.android.tv.settings.connectivity.NetworkFragment")
                for item in root.iter():
                    self.assertNotIn(item.get(ANDROID + "key"),
                                     ("remotes_and_accessories", "connected_devices", "connected_devices_slice"))
                    self.assertNotEqual(item.get(ANDROID + "fragment"), BLUETOOTH_FRAGMENT)

        for layout in NETWORK_LAYOUTS:
            with self.subTest(layout=layout):
                root = ElementTree.parse(RES / layout).getroot()
                self.assertEqual(root[0].get(ANDROID + "key"), "wifi_enable")
                row = self.preference(layout, "remotes_and_accessories")
                self.assertEqual(root[1].get(ANDROID + "key"), row.get(ANDROID + "key"))
                self.assertEqual(row.get(ANDROID + "title"), "@string/remotes_and_accessories_category_title")
                self.assertEqual(row.get(ANDROID + "fragment"), BLUETOOTH_FRAGMENT)
                # Pair through the native restricted add row, never bypass bonded-device management.
                self.assertIsNone(row.find("intent"))

        for directory in ("values", "values-ko"):
            strings = ElementTree.parse(APP / "res" / directory / "strings.xml")
            self.assertEqual(strings.findtext("string[@name='remotes_and_accessories_category_title']"),
                             "블루투스 연결")
            self.assertEqual(strings.findtext("string[@name='accessories_add']"), "블루투스 기기 추가")

    def test_network_fragment_contract(self):
        # NetworkFragment casts these preferences before any user interaction.
        widget = "com.android.tv.settings.widget."
        restricted = "com.android.settingslib.RestrictedPreference"
        for layout in NETWORK_LAYOUTS:
            with self.subTest(layout=layout):
                two_panel = layout == "network_x.xml"
                types = {
                    "wifi_enable": widget + "SwitchWithSoundPreference" if two_panel else "SwitchPreference",
                    "wifi_list": "com.android.tv.settings.connectivity.CollapsibleCategory",
                    "wifi_collapse": "Preference",
                    "wifi_other": "PreferenceCategory",
                    "wifi_add": restricted,
                    "wifi_add_easyconnect": restricted,
                    "wifi_always_scan": widget + "CustomContentDescriptionSwitchPreference"
                                        if two_panel else "SwitchPreference",
                    "wifi_thread_network": widget + "CustomContentDescriptionSwitchPreference",
                    "share_thread_network": "Preference",
                    "ethernet": "PreferenceCategory",
                    "ethernet_status": "Preference",
                    "ethernet_proxy": "Preference",
                    "ethernet_dhcp": "Preference",
                    "network_diagnostics": "Preference",
                }
                for key, tag in types.items():
                    self.assertEqual(self.preference(layout, key).tag, tag, key)
                add = self.preference(layout, "wifi_add").find("intent")
                self.assertEqual(add.get(ANDROID + "targetClass"),
                                 "com.android.tv.settings.connectivity.AddWifiNetworkActivity")
                # Without a slice provider this crashes onAttached in the two-panel preview.
                self.assertIsNone(ElementTree.parse(RES / layout).find(
                    ".//com.android.tv.twopanelsettings.slices.EmbeddedSlicePreference"))

    def test_vendor_fragment_is_reserved_for_home_settings(self):
        # The CT1105 uses the vendor channel screen as a native two-panel XML loader.
        # Re-enabling channel settings would expose the wrong screen.
        config = ElementTree.parse(APP / "res/values/config.xml")
        self.assertEqual(config.findtext("bool[@name='config_hide_channels_and_inputs']"), "true")
        for layout in MAIN_LAYOUTS:
            with self.subTest(layout=layout):
                root = ElementTree.parse(RES / layout).getroot()
                keys = {item.get(ANDROID + "key") for item in root.iter()}
                self.assertFalse(keys & {"channels_and_inputs", "channels_and_inputs_slice"})
                owners = [item.get(ANDROID + "key") for item in root.iter()
                          if item.get(ANDROID + "fragment") == HOME_FRAGMENT]
                self.assertEqual(owners, ["ct1105_home_settings"])

    def check_home_intent(self, item, title, suffix, preview=False):
        manifest = ElementTree.parse(APP.parent / "HomePanelTV/AndroidManifest.xml").getroot()
        package = manifest.get("package")
        activity = manifest.find(f"application/activity[@{ANDROID}name='.HomeSettingsActivity']")
        self.assertIsNotNone(activity)
        self.assertEqual(activity.get(ANDROID + "exported"), "true")
        actions = {item.get(ANDROID + "name") for item in activity.findall("intent-filter/action")}
        self.assertEqual(item.get(ANDROID + "title"), title)
        if preview:
            self.assertEqual(item.tag, panel_layouts.WIDGETS + "PanelPreviewPreference")
            self.assertEqual(item.get(ANDROID + "fragment"), panel_layouts.WIDGETS + "PanelPreviewFragment")
            extras = {e.get(ANDROID + "name"): e.get(ANDROID + "value") for e in item.findall("extra")}
            self.assertEqual(extras, {"ct1105_preview": suffix, "ct1105_title": title})
        else:
            self.assertEqual(item.tag, "Preference")
            self.assertIsNone(item.get(ANDROID + "fragment"))
        self.assertEqual(len(item.findall("intent")), 1)
        intent = item.find("intent")
        self.assertEqual(intent.get(ANDROID + "targetPackage"), package)
        self.assertEqual(intent.get(ANDROID + "targetClass"), package + ".HomeSettingsActivity")
        action = package + ".action." + suffix
        self.assertEqual(intent.get(ANDROID + "action"), action)
        self.assertIn(action, actions)

    def test_home_settings_intents_match_exported_activity(self):
        screen = ElementTree.parse(RES / "channels_and_inputs_vendor.xml").getroot()
        self.assertEqual(screen.get(ANDROID + "title"), "홈설정")
        self.assertEqual(len(screen), len(HOME_ACTIONS))
        for item, (title, suffix) in zip(screen, HOME_ACTIONS):
            with self.subTest(title=title):
                self.check_home_intent(item, title, suffix)

    def check_sound_mode(self, display, preview=False):
        category = panel_layouts.row(display, "sound_category")
        mode = panel_layouts.row(display, "ct1105_sound_mode")
        system_sound = panel_layouts.row(display, "sound_effects")
        start = list(display).index(category)
        self.assertEqual(display[start:start + 3], [category, mode, system_sound])
        self.assertEqual(system_sound.tag, panel_layouts.SWITCH)
        self.check_home_intent(mode, "음향 모드", "SOUND_MODE", preview)

    def check_pq_modes(self, display):
        hdmi = panel_layouts.row(display, "ct1105_hdmi")
        picture = panel_layouts.row(display, "ct1105_picture_mode")
        eyecare = panel_layouts.row(display, "ct1105_eye_care")
        start = list(display).index(hdmi)
        self.assertEqual(display[start:start + 3], [hdmi, picture, eyecare])
        self.check_home_intent(picture, "화질 모드", "PICTURE_MODE")
        self.check_home_intent(eyecare, "시력 보호", "EYE_CARE")

    def test_base_sound_mode(self):
        for layout in ("display_sound.xml", "display_sound_x.xml"):
            with self.subTest(layout=layout):
                root = ElementTree.parse(RES / layout).getroot()
                self.check_sound_mode(root)
                self.check_pq_modes(root)

    def test_settings_panel_locations(self):
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "res"
            panel_layouts.prepare(RES.parent, dest)
            self.check_layouts(dest)

    def check_layouts(self, dest):
        home = ElementTree.parse(dest / "xml" / "channels_and_inputs_vendor.xml").getroot()
        self.assertEqual(len(home), len(HOME_ACTIONS))
        for item, (title, action) in zip(home, HOME_ACTIONS):
            self.check_home_intent(item, title, action, preview=True)
        for values in ("values", "values-ko"):
            strings = ElementTree.parse(dest / values / "strings.xml")
            self.assertEqual(strings.findtext("string[@name='device_daydreams_none']"), "사용 안 함")
        config = ElementTree.parse(dest / "values/config.xml")
        group = config.find("string-array[@name='config_preinstalled_display_services']")
        self.assertEqual([item.text for item in group], ["org.ct1105.remotekeys.tv/.RemoteKeysService"])
        keyboard = ElementTree.parse(dest / "xml/keyboard.xml").getroot()
        self.assertEqual(panel_layouts.row(keyboard, "currentKeyboard").tag, "ListPreference")
        self.assertEqual(panel_layouts.row(keyboard, "autofillCategory").tag, "PreferenceCategory")
        self.assertEqual(panel_layouts.row(keyboard, "accessibility_key_repeat").get(ANDROID + "fragment"),
                         "com.android.tv.settings.accessibility.AccessibilityKeyRepeatFragment")
        self.assertEqual(panel_layouts.row(keyboard, "toggle_bounce_key").tag,
                         panel_layouts.WIDGETS + "PanelSwitchPreference")
        for suffix, access_file in (("", "accessibility.xml"), ("_x", "accessibility_two_panel.xml")):
            with self.subTest(variant=suffix):
                main = ElementTree.parse(dest / "xml" / f"main_prefs{suffix}.xml").getroot()
                apps = panel_layouts.row(main, "applications")
                self.assertEqual(apps.get(ANDROID + "title"), "앱 및 저장소")
                self.assertEqual(apps.get(ANDROID + "fragment"), panel_layouts.WIDGETS + "AppsStorageFragment")
                self.assertNotIn("accessibility", [item.get(ANDROID + "key") for item in main.iter()])
                system_file = "device_x.xml" if suffix else "device_two_panel.xml"
                system = ElementTree.parse(dest / "xml" / system_file).getroot()
                system_keys = {item.get(ANDROID + "key") for item in system.iter()}
                self.assertFalse(system_keys & {"storage", "daydream", "energysaver", "power_and_energy"})
                self.assertEqual(panel_layouts.row(system, "accessibility").get(ANDROID + "fragment"),
                                 "com.android.tv.settings.accessibility.AccessibilityFragment")
                menu = list(panel_layouts.row(main, "general_settings"))
                display_entry = panel_layouts.row(main, "display_and_sound")
                sound_entry = panel_layouts.row(main, "ct1105_sound")
                self.assertIs(menu[menu.index(display_entry) + 1], sound_entry)
                self.assertEqual(display_entry.get(ANDROID + "title"), "화면")
                self.assertEqual(sound_entry.get(ANDROID + "title"), "소리")
                self.assertEqual(display_entry.get(ANDROID + "fragment"), panel_layouts.WIDGETS + "PanelDisplayFragment")
                self.assertEqual(sound_entry.get(ANDROID + "fragment"),
                                 "com.android.tv.settings.device.displaysound.DisplaySoundFragment")
                display = ElementTree.parse(dest / "xml" / "advanced_display.xml").getroot()
                audio = ElementTree.parse(dest / "xml" / f"display_sound{suffix}.xml").getroot()
                self.assertEqual(display.get(ANDROID + "title"), "화면")
                self.assertEqual(audio.get(ANDROID + "title"), "소리")
                self.assertEqual([item.get(ANDROID + "title") for item in display], [
                    "화면 밝기 조절", "화면 출력 및 HDMI", "화질 모드", "시력 보호", "배경화면", "화면 보호기",
                    "텍스트 크기 조정", "텍스트 굵게 표시", "색상 보정", "고대비 텍스트"])
                self.assertEqual([item.get(ANDROID + "title") for item in audio],
                                 ["음향 모드", "시스템 사운드", "오디오 설명", "자막"])
                self.check_home_intent(audio[0], "음향 모드", "SOUND_MODE", preview=True)
                self.assertEqual(audio[1].tag, panel_layouts.SWITCH)
                for i, (title, action) in enumerate((("화면 출력 및 HDMI", "HDMI"),
                                                       ("화질 모드", "PICTURE_MODE"),
                                                       ("시력 보호", "EYE_CARE"),
                                                       ("배경화면", "WALLPAPER")), 1):
                    self.check_home_intent(display[i], title, action, preview=True)
                self.assertEqual(display[0].get(ANDROID + "fragment"),
                                 panel_layouts.WIDGETS + "BrightnessInfoFragment")
                self.assertIsNone(display[0].find("intent"))
                self.assertEqual(panel_layouts.row(display, "daydream").get(ANDROID + "fragment"),
                                 panel_layouts.WIDGETS + "PanelDaydreamFragment")
                correction = panel_layouts.row(display, "color_correction_only_twopanel")
                self.assertEqual(correction.get(ANDROID + "fragment"),
                                 "com.android.tv.settings.accessibility.AccessibilityColorCorrectionPreferenceFragment")
                self.assertEqual(audio[-1].find("intent").get(ANDROID + "targetClass"),
                                 "com.android.tv.settings.system.CaptionSetupActivity")
                access = ElementTree.parse(dest / "xml" / access_file).getroot()
                hidden = panel_layouts.row(access, "accessibility_display_category")
                self.assertEqual(hidden.tag, panel_layouts.WIDGETS + "MovedCategory")
                self.assertEqual([category.get(ANDROID + "key") for category in access if category != hidden],
                                 ["accessibility_interaction_controls_category", "accessibility_services_category"])
                controls = panel_layouts.row(access, "accessibility_interaction_controls_category")
                self.assertEqual([item.get(ANDROID + "key") for item in controls], ["accessibility_timeout"])
                self.assertEqual(panel_layouts.row(hidden, "toggle_bounce_key").tag, panel_layouts.SWITCH)
                for key in ("toggle_bold_text", "toggle_high_text_contrast", "toggle_audio_description"):
                    control = panel_layouts.row(audio if key == "toggle_audio_description" else display, key)
                    self.assertEqual(control.tag, panel_layouts.WIDGETS + "PanelSwitchPreference")
                    self.assertEqual(control.get(ANDROID + "persistent"), "false")
                    self.assertEqual(panel_layouts.row(hidden, key).tag, panel_layouts.SWITCH)

                network = ElementTree.parse(dest / "xml" / f"network{suffix}.xml").getroot()
                bluetooth = panel_layouts.row(network, "ct1105_bluetooth")
                self.assertIs(network[1], bluetooth)
                self.assertEqual(bluetooth.tag, panel_layouts.WIDGETS + "InlineBluetoothPreference")
                self.assertEqual(bluetooth.get(ANDROID + "title"), "@string/remotes_and_accessories_category_title")
                self.assertEqual(bluetooth.get(ANDROID + "fragment"), panel_layouts.WIDGETS + "PanelPreviewFragment")
                self.assertIsNone(bluetooth.find("intent"))
                remote = panel_layouts.row(network, "ct1105_remote_service")
                self.assertIs(network[2], remote)
                self.assertEqual(remote.tag, panel_layouts.WIDGETS + "RemoteServicePreference")
                self.assertEqual(remote.get(ANDROID + "fragment"),
                                 "com.android.tv.settings.accessibility.AccessibilityServiceFragment")

    def test_panel_text_only_rows(self):
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "panel"
            panel_layouts.prepare(APP / "res", dest)
            layouts = list((dest / "xml").glob("*.xml"))
            self.assertTrue(set(MAIN_LAYOUTS + NETWORK_LAYOUTS).issubset(p.name for p in layouts))
            for layout in layouts:
                for node in ElementTree.parse(layout).iter():
                    self.assertNotIn(ANDROID + "icon", node.attrib, layout.name)
            theme = ElementTree.parse(dest / "values/panel_theme.xml")
            dims = {node.get("name"): node.text for node in theme.findall("dimen")}
            for key in ("lb_preference_item_icon_size", "preference_icon_offset"):
                self.assertEqual(dims[key], "0dp", key)
            inset = 12 + int(dims["lb_preference_item_icon_margin_end"].removesuffix("dp"))
            self.assertEqual(inset, 25)
            self.assertEqual(dims["tp_preference_category_title_padding_start"], f"{inset}dp")
            self.assertEqual(dims["tp_preference_min_height"], "56dp")

    def test_panel_colors_and_remote_focus(self):
        panel = APP / "panel-res"
        theme = ElementTree.parse(panel / "values/panel_theme.xml")
        colors = {node.get("name"): node.text for node in theme.findall("color")}
        for color in colors.values():
            self.assertRegex(color, r"^#[0-9A-F]{6}$", "Opaque RGB expected")
        selector = ElementTree.parse(panel / "drawable/preference_item_background.xml").getroot()
        self.assertEqual(selector[0].get(ANDROID + "state_pressed"), "true")
        self.assertEqual(selector[1].get(ANDROID + "state_focused"), "true")
        self.assertEqual(selector[2].get(ANDROID + "state_selected"), "true")
        self.assertEqual(selector[1].get(ANDROID + "drawable"), "@drawable/two_panel_preference_focused")
        focused = ElementTree.parse(panel / "drawable/two_panel_preference_focused.xml").getroot()
        fills = [node.find("solid").get(ANDROID + "color")
                 for node in (selector[0].find("shape"), focused, selector[2].find("shape"),
                              selector[-1].find("shape"))]
        self.assertEqual(len(set(fills)), 4)

        def luminance(rgb):
            channels = [int(rgb[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            return sum(w * (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4)
                       for x, w in zip(channels, (0.2126, 0.7152, 0.0722)))

        for kind in ("primary", "secondary"):
            key = "tp_preference_item_" + kind + "_text_"
            foreground = ElementTree.parse(panel / "color" / (key + "color_selector.xml")).getroot()
            for index, state in enumerate(("pressed", "focused")):
                self.assertEqual(foreground[index].get(ANDROID + "state_" + state), "true")
                self.assertEqual(foreground[index].get(ANDROID + "color"), "@color/" + key + "focused_color")
            for bg, state in zip(fills, ("focused", "focused", "default", "default")):
                lo, hi = sorted([luminance(bg), luminance(colors[key + state + "_color"])])
                self.assertGreaterEqual((hi + .05) / (lo + .05), 4.5, (kind, state, bg))

    def test_base_overlay_does_not_require_panel_classes(self):
        for file in RES.glob("*.xml"):
            self.assertNotIn(panel_layouts.WIDGETS, file.read_text())
        for layout in ("display_sound.xml", "display_sound_x.xml"):
            self.assertEqual(self.preference(layout, "daydream").get(ANDROID + "fragment"),
                             "com.android.tv.settings.device.display.daydream.DaydreamFragment")
            hdmi = self.preference(layout, "ct1105_hdmi").find("intent")
            self.assertEqual(hdmi.get(ANDROID + "action"), "org.ct1105.homepanel.tv.action.HDMI")
            self.assertEqual(hdmi.get(ANDROID + "targetClass"), "org.ct1105.homepanel.tv.HomeSettingsActivity")
            self.assertIn(hdmi.get(ANDROID + "action"), (APP.parent / "HomePanelTV/AndroidManifest.xml").read_text())
            fallback = self.preference(layout, "brightness").find("intent")
            self.assertEqual(fallback.get(ANDROID + "action"), "org.ct1105.homepanel.tv.action.BRIGHTNESS")

    def test_reboot_is_a_long_click_preference(self):
        # DevicePrefFragment casts this preference while opening System,
        # before the user actually selects Reboot.
        for layout in ("device_x.xml", "device_two_panel.xml"):
            with self.subTest(layout=layout):
                reboot = self.preference(layout, "reboot")
                self.assertEqual(reboot.tag, "com.android.tv.settings.LongClickPreference")
                self.assertEqual(reboot.get(ANDROID + "fragment"),
                                 "com.android.tv.settings.about.RebootConfirmFragment")


if __name__ == "__main__":
    unittest.main()
