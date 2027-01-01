"""Build the CT1105 menu variant only for a TvSettings host with the panel widgets."""

from pathlib import Path
import shutil
import xml.etree.ElementTree as ET
import zipfile


NS = "http://schemas.android.com/apk/res/android"
ET.register_namespace("android", NS)
A = "{" + NS + "}"
KEY = A + "key"
WIDGETS = "com.android.tv.settings.ct1105."
REMOTE = "org.ct1105.remotekeys.tv/.RemoteKeysService"
SWITCH = "com.android.tv.settings.widget.SwitchWithSoundPreference"


def check_host(apk):
    with zipfile.ZipFile(apk) as archive:
        code = archive.read("classes3.dex")
        for widget in ("MovedCategory", "PanelSwitchPreference", "RemoteServicePreference",
                       "InlineBluetoothPreference",
                       "BrightnessInfoFragment", "AppsStorageFragment", "PanelDisplayFragment",
                       "PanelPreviewPreference", "PanelPreviewFragment",
                       "PanelDaydreamFragment", "PanelBootReceiver"):
            descriptor = "L" + (WIDGETS + widget).replace(".", "/") + ";"
            if descriptor.encode() not in code:
                raise ValueError("Missing TvSettingsPanel widget " + widget)


def row(root, key):
    matches = [e for e in root.iter() if e.get(KEY) == key]
    if len(matches) != 1:
        raise ValueError(f"Expected a single preference for {key}")
    return matches[0]


def write(path, root):
    # The non-panel RRO keeps its original artwork. Only the panel menu is text-only.
    if root.tag == "PreferenceScreen":
        for item in root.iter():
            item.attrib.pop(A + "icon", None)
    ET.indent(root)
    ET.ElementTree(root).write(path, xml_declaration=True, encoding="utf-8")


def move_preferences(accessibility, display, network, color_key):
    # These keys are looked up unconditionally by the stock AccessibilityFragment.
    # Retain only non-persistent placeholders inside an invisible category.
    hidden = ET.Element(WIDGETS + "MovedCategory", {KEY: "accessibility_display_category"})

    def moved_switch(key):
        switch = row(accessibility, key)
        switch.tag = WIDGETS + "PanelSwitchPreference"
        switch.set(A + "persistent", "false")
        ET.SubElement(hidden, SWITCH, {KEY: key, A + "persistent": "false"})
        return switch

    # Text size is already provided by DisplaySoundFragment.
    sound_index = list(display).index(row(display, "sound_category"))
    display[sound_index:sound_index] = [
        moved_switch("toggle_bold_text"), row(accessibility, color_key),
        moved_switch("toggle_high_text_contrast"),
    ]
    ET.SubElement(hidden, "Preference", {KEY: color_key})
    display.append(moved_switch("toggle_audio_description"))
    display.append(row(accessibility, "captions"))
    for key in ("accessibility_display_category", "accessibility_audio_and_onscreen_text_category",
                "accessibility_experimental_category"):
        accessibility.remove(row(accessibility, key))
    controls = row(accessibility, "accessibility_interaction_controls_category")
    controls.remove(row(controls, "accessibility_key_repeat"))
    controls.remove(row(controls, "toggle_bounce_key"))
    ET.SubElement(hidden, SWITCH, {KEY: "toggle_bounce_key", A + "persistent": "false"})
    accessibility.append(hidden)

    remote = ET.Element(WIDGETS + "RemoteServicePreference", {
        KEY: "ct1105_remote_service", A + "title": "테이블 TV 리모컨",
        A + "fragment": "com.android.tv.settings.accessibility.AccessibilityServiceFragment",
    })
    bluetooth = row(network, "remotes_and_accessories")
    bluetooth.tag = WIDGETS + "InlineBluetoothPreference"
    bluetooth.set(KEY, "ct1105_bluetooth")
    del bluetooth.attrib[A + "fragment"]
    network.insert(list(network).index(bluetooth) + 1, remote)


def add_preview(item, action=None):
    # TwoPanel deduplicates previews by class and the entire argument bundle.
    # Keep the intent for Right/OK, but never dispatch it on focus.
    if action is None:
        intent = item.find("intent")
        if intent is None or intent.get(A + "targetClass") != "org.ct1105.homepanel.tv.HomeSettingsActivity":
            raise ValueError("Expected a HomeSettingsActivity action")
        action = intent.attrib[A + "action"].rsplit(".", 1)[1]
        item.tag = WIDGETS + "PanelPreviewPreference"
    item.set(A + "fragment", WIDGETS + "PanelPreviewFragment")
    for name, value in (("ct1105_preview", action), ("ct1105_title", item.attrib[A + "title"])):
        ET.SubElement(item, "extra", {A + "name": name, A + "value": value})


def prepare(source, dest):
    """Keep the base RRO installable on images without the additional classes."""
    shutil.copytree(source, dest)
    shutil.copytree(Path(__file__).parent / "panel-res", dest, dirs_exist_ok=True)
    xml = dest / "xml"
    home_path = xml / "channels_and_inputs_vendor.xml"
    home = ET.parse(home_path).getroot()
    for key in ("panel_address", "connection_status", "refresh_panel", "ir_remote"):
        add_preview(row(home, key))
    write(home_path, home)
    for suffix, access_file, color in [
        ("", "accessibility.xml", "color_correction_only_classic"),
        ("_x", "accessibility_two_panel.xml", "color_correction_only_twopanel"),
    ]:
        main_path = xml / f"main_prefs{suffix}.xml"
        main = ET.parse(main_path).getroot()
        settings = row(main, "general_settings")
        display = row(main, "display_and_sound")
        # Keep the native fragment on the sound page. It owns system sound effects.
        sound = ET.Element("Preference", {
            KEY: "ct1105_sound", A + "title": "소리", A + "fragment": display.get(A + "fragment"),
        })
        display.set(A + "title", "화면")
        display.set(A + "fragment", WIDGETS + "PanelDisplayFragment")
        settings.insert(list(settings).index(display) + 1, sound)
        apps = row(main, "applications")
        apps.set(A + "title", "앱 및 저장소")
        apps.set(A + "fragment", WIDGETS + "AppsStorageFragment")
        write(main_path, main)
        device_path = xml / ("device_x.xml" if suffix else "device_two_panel.xml")
        device = ET.parse(device_path).getroot()
        device.remove(row(device, "storage"))
        write(device_path, device)
        paths = (xml / access_file, xml / f"display_sound{suffix}.xml", xml / f"network{suffix}.xml")
        roots = [ET.parse(path).getroot() for path in paths]
        move_preferences(*roots, color)
        for key in ("ct1105_hdmi", "ct1105_picture_mode", "ct1105_eye_care", "ct1105_sound_mode"):
            add_preview(row(roots[1], key))
        add_preview(row(roots[2], "ct1105_bluetooth"), "BLUETOOTH")
        # TwoPanel loads display_sound.xml and accessibility_two_panel.xml.
        brightness = row(roots[1], "brightness")
        brightness.remove(brightness.find("intent"))
        brightness.set(A + "fragment", WIDGETS + "BrightnessInfoFragment")
        row(roots[1], "daydream").set(A + "fragment", WIDGETS + "PanelDaydreamFragment")
        if color == "color_correction_only_classic":
            correction = row(roots[1], color)
            correction.remove(correction.find("intent"))
            correction.set(KEY, "color_correction_only_twopanel")
            correction.set(A + "fragment",
                           "com.android.tv.settings.accessibility.AccessibilityColorCorrectionPreferenceFragment")
        combined = roots[1]
        split = list(combined).index(row(combined, "sound_category"))
        audio = ET.Element("PreferenceScreen", {A + "title": "소리"})
        audio.extend(combined[split + 1:])
        roots[1] = audio
        if suffix == "_x":
            # Both preference variants share the same TV display page.
            screen = ET.Element("PreferenceScreen", {A + "title": "화면"})
            screen.extend(combined[1:split])
            wallpaper = ET.Element("Preference", {KEY: "ct1105_wallpaper", A + "title": "배경화면"})
            ET.SubElement(wallpaper, "intent", {
                A + "action": "org.ct1105.homepanel.tv.action.WALLPAPER",
                A + "targetPackage": "org.ct1105.homepanel.tv",
                A + "targetClass": "org.ct1105.homepanel.tv.HomeSettingsActivity",
            })
            add_preview(wallpaper)
            screen.insert(list(screen).index(row(screen, "daydream")), wallpaper)
            write(xml / "advanced_display.xml", screen)
        for path, root in zip(paths, roots):
            write(path, root)

    # Turning off the automatic clock keeps this panel awake.
    for values in ("values", "values-ko"):
        strings = dest / values / "strings.xml"
        resources = ET.parse(strings).getroot()
        ET.SubElement(resources, "string", {"name": "device_daydreams_none"}).text = "사용 안 함"
        write(strings, resources)

    # Native discovery groups only this service under the hidden category. Other
    # accessibility services and the built-in service confirmation flow stay intact.
    config = dest / "values/config.xml"
    root = ET.parse(config).getroot()
    group = ET.SubElement(root, "string-array", {"name": "config_preinstalled_display_services",
                                                "translatable": "false"})
    ET.SubElement(group, "item").text = REMOTE
    write(config, root)
