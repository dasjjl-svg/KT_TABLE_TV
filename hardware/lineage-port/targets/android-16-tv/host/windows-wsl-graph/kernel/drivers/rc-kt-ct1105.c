// SPDX-License-Identifier: GPL-2.0+
/*
 * Keymap for KT GiGA Genie TableTV / Kaonmedia CT1105-SB IR remote controller
 *
 * Extracted 1:1 from CT1105-SB stock /system/etc/key.xml (NEC Extended protocol,
 * address 0x3915: raw HiSilicon NEC words 0xddDD1539 -> RC_SCANCODE_NECX(0x3915, DD)).
 */

#include <linux/module.h>
#include <media/rc-map.h>

#define RC_MAP_KT_CT1105 "rc-kt-ct1105"

static struct rc_map_table kt_ct1105[] = {
	/* Power & Navigation */
	{ 0x391500, KEY_POWER },		/* 0xff001539 power */
	{ 0x391590, KEY_SLEEP },		/* 0x6f901539 passive power */
	{ 0x391511, KEY_UP },			/* 0xee111539 up */
	{ 0x391515, KEY_DOWN },			/* 0xea151539 down */
	{ 0x391512, KEY_LEFT },			/* 0xed121539 left */
	{ 0x391514, KEY_RIGHT },		/* 0xeb141539 right */
	{ 0x391513, KEY_OK },			/* 0xec131539 ok / enter */
	{ 0x391561, KEY_BACK },			/* 0x9e611539 back */
	{ 0x391562, KEY_EXIT },			/* 0x9d621539 exit */
	{ 0x39156b, KEY_HOME },			/* 0x946b1539 G key / Home */
	{ 0x391541, KEY_MENU },			/* 0xbe411539 menu */

	/* Volume & Channel */
	{ 0x391518, KEY_MUTE },			/* 0xe7181539 mute */
	{ 0x39151f, KEY_VOLUMEUP },		/* 0xe01f1539 volume up */
	{ 0x391540, KEY_VOLUMEDOWN },		/* 0xbf401539 volume down */
	{ 0x391549, KEY_CHANNELUP },		/* 0xb6491539 channel up */
	{ 0x39154a, KEY_CHANNELDOWN },		/* 0xb54a1539 channel down */

	/* Numeric Pad & Text Editing (RemoteHangulIME / HomeBrowserTV) */
	{ 0x391503, KEY_1 },			/* 0xfc031539 1 */
	{ 0x391504, KEY_2 },			/* 0xfb041539 2 */
	{ 0x391505, KEY_3 },			/* 0xfa051539 3 */
	{ 0x391506, KEY_4 },			/* 0xf9061539 4 */
	{ 0x391507, KEY_5 },			/* 0xf8071539 5 */
	{ 0x391508, KEY_6 },			/* 0xf7081539 6 */
	{ 0x391509, KEY_7 },			/* 0xf6091539 7 */
	{ 0x39150a, KEY_8 },			/* 0xf50a1539 8 */
	{ 0x39150b, KEY_9 },			/* 0xf40b1539 9 */
	{ 0x39150c, KEY_0 },			/* 0xf30c1539 0 */
	{ 0x39154e, KEY_NUMERIC_STAR },		/* 0xb14e1539 * */
	{ 0x39154f, KEY_NUMERIC_POUND },	/* 0xb04f1539 # */
	{ 0x391516, KEY_BACKSPACE },		/* 0xe9161539 delete */
	{ 0x39150d, KEY_HANGEUL },		/* 0xf20d1539 Kor To Eng */

	/* Media Transport */
	{ 0x391560, KEY_PLAYPAUSE },		/* 0x9f601539 play/pause */
	{ 0x391563, KEY_STOPCD },		/* 0x9c631539 stop */
	{ 0x391564, KEY_FASTFORWARD },		/* 0x9b641539 fast forward */
	{ 0x391565, KEY_REWIND },		/* 0x9a651539 rewind */

	/* Color & Function Keys */
	{ 0x39151c, KEY_RED },			/* 0xe31c1539 red */
	{ 0x39151d, KEY_GREEN },		/* 0xe21d1539 green */
	{ 0x39151a, KEY_YELLOW },		/* 0xe51a1539 yellow */
	{ 0x39151e, KEY_BLUE },			/* 0xe11e1539 blue */
	{ 0x39151b, KEY_EPG },			/* 0xe41b1539 program guide */
	{ 0x391574, KEY_SEARCH },		/* 0x8b741539 search */
	{ 0x391582, KEY_VOICECOMMAND },		/* 0x7d821539 TableTV Voice Search */
	{ 0x3915f2, KEY_VOICEMAIL },		/* 0x0df21539 Voice Search */
	{ 0x3915f1, KEY_BLUETOOTH },		/* 0x0ef11539 BT RCU Pairing */
	{ 0x391571, KEY_F2 },			/* 0x8e711539 movie */
	{ 0x391572, KEY_F3 },			/* 0x8d721539 TV playback */
	{ 0x391575, KEY_F4 },			/* 0x8a751539 App store */
	{ 0x39156a, KEY_F6 },			/* 0x956a1539 My menu */
	{ 0x391576, KEY_F7 },			/* 0x89761539 Shopping */
	{ 0x391543, KEY_F8 },			/* 0xbc431539 Widget */
	{ 0x39154d, KEY_WWW },			/* 0xb24d1539 Web Search */
	{ 0x391591, KEY_F11 },			/* 0x6e911539 month movie */
	{ 0x39156c, KEY_PHONE },		/* 0x936c1539 Call key */
	{ 0x391592, KEY_MEDIA },		/* 0x6d921539 Music key */

	/* Kids Remote Keys */
	{ 0x3915c2, BTN_9 },
	{ 0x3915c3, KEY_F5 },
	{ 0x3915c4, BTN_TR },
	{ 0x3915c5, BTN_TR2 },
	{ 0x3915c6, BTN_0 },
	{ 0x3915c7, BTN_1 },
	{ 0x3915c8, BTN_2 },
	{ 0x3915c9, BTN_3 },
	{ 0x3915b1, BTN_4 },
};

static struct rc_map_list kt_ct1105_map = {
	.map = {
		.scan     = kt_ct1105,
		.size     = ARRAY_SIZE(kt_ct1105),
		.rc_proto = RC_PROTO_NECX,
		.name     = RC_MAP_KT_CT1105,
	}
};

static int __init init_rc_map_kt_ct1105(void)
{
	return rc_map_register(&kt_ct1105_map);
}

static void __exit exit_rc_map_kt_ct1105(void)
{
	rc_map_unregister(&kt_ct1105_map);
}

module_init(init_rc_map_kt_ct1105)
module_exit(exit_rc_map_kt_ct1105)

MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("KT GiGA Genie TableTV (CT1105-SB) NECX IR remote keymap");
