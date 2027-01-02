// SPDX-License-Identifier: GPL-2.0
/*
 * Front keys of the KT table TV CT1105-BW
 *
 * Power, volume and source are wired to an MSP430 on a GPIO driven I2C bus. A
 * read returns two bytes, the state of its LED and one bit for each key that is
 * down. The controller reports a change with an edge on a GPIO line. The
 * microphone and Bluetooth keys are wired to GPIO lines directly.
 *
 * The input device has the name and the ids of the CT1105-SB front panel, so
 * Android uses the same key layout and the same key service for both boards.
 */
#include <linux/gpio/consumer.h>
#include <linux/i2c.h>
#include <linux/input.h>
#include <linux/interrupt.h>
#include <linux/module.h>
#include <linux/workqueue.h>

#define KEYS_SETTLE_MS	15	/* contact bounce */
#define KEYS_HOLD_MS	100	/* read again while a key is down */
#define KEYS_MAX_ERRORS	3

#define KEYS_MSP430	4
#define KEYS_MSP430_MASK	GENMASK(KEYS_MSP430 - 1, 0)

static const struct {
	const char *gpio;
	unsigned int code;
} ct1105_bw_keymap[] = {
	{ NULL, KEY_POWER },
	{ NULL, KEY_VOLUMEDOWN },
	{ NULL, KEY_VOLUMEUP },
	{ NULL, KEY_VIDEO_NEXT },
	{ "mic-mute", KEY_MICMUTE },
	{ "bluetooth", KEY_BLUETOOTH },
};

struct ct1105_bw_keys {
	struct i2c_client *client;
	struct input_dev *input;
	struct gpio_desc *gpio[ARRAY_SIZE(ct1105_bw_keymap)];
	struct delayed_work work;
	unsigned long down;
	unsigned long ignored;	/* down since boot, not pressed by the user */
	unsigned int errors;
};

static unsigned long ct1105_bw_keys_read(struct ct1105_bw_keys *keys)
{
	unsigned long state = 0;
	u8 reply[2];
	int i;

	if (i2c_master_recv(keys->client, reply, sizeof(reply)) == sizeof(reply) &&
	    !(reply[1] & ~KEYS_MSP430_MASK)) {
		keys->errors = 0;
		state = reply[1];
	} else if (keys->errors < KEYS_MAX_ERRORS) {
		/* Keep the last state for a moment, then release the keys. */
		if (++keys->errors < KEYS_MAX_ERRORS)
			state = keys->down & KEYS_MSP430_MASK;
		else
			dev_warn_ratelimited(&keys->client->dev, "no valid answer\n");
	}

	for (i = KEYS_MSP430; i < ARRAY_SIZE(ct1105_bw_keymap); i++)
		if (gpiod_get_value_cansleep(keys->gpio[i]) > 0)
			state |= BIT(i);
	return state;
}

static void ct1105_bw_keys_work(struct work_struct *work)
{
	struct ct1105_bw_keys *keys = container_of(to_delayed_work(work),
						   struct ct1105_bw_keys, work);
	unsigned long state = ct1105_bw_keys_read(keys);
	int i;

	keys->ignored &= state;
	keys->down = state;
	for (i = 0; i < ARRAY_SIZE(ct1105_bw_keymap); i++)
		input_report_key(keys->input, ct1105_bw_keymap[i].code,
				 state & ~keys->ignored & BIT(i));
	input_sync(keys->input);

	/* Do not depend on the edge of the release. */
	if (state || (keys->errors && keys->errors < KEYS_MAX_ERRORS))
		queue_delayed_work(system_freezable_wq, &keys->work,
				   msecs_to_jiffies(KEYS_HOLD_MS));
}

static irqreturn_t ct1105_bw_keys_irq(int irq, void *data)
{
	struct ct1105_bw_keys *keys = data;

	mod_delayed_work(system_freezable_wq, &keys->work,
			 msecs_to_jiffies(KEYS_SETTLE_MS));
	return IRQ_HANDLED;
}

static void ct1105_bw_keys_cancel(void *data)
{
	struct ct1105_bw_keys *keys = data;

	cancel_delayed_work_sync(&keys->work);
}

static int ct1105_bw_keys_probe(struct i2c_client *client)
{
	const unsigned long edges = IRQF_TRIGGER_RISING | IRQF_TRIGGER_FALLING;
	struct device *dev = &client->dev;
	struct ct1105_bw_keys *keys;
	struct input_dev *input;
	int i, irq, err;

	if (client->irq <= 0)
		return dev_err_probe(dev, -EINVAL, "no interrupt\n");
	keys = devm_kzalloc(dev, sizeof(*keys), GFP_KERNEL);
	input = devm_input_allocate_device(dev);
	if (!keys || !input)
		return -ENOMEM;
	keys->client = client;
	keys->input = input;
	INIT_DELAYED_WORK(&keys->work, ct1105_bw_keys_work);

	input->name = "ct1105-keys";
	input->phys = "ct1105/input0";
	input->id.bustype = BUS_HOST;
	input->id.vendor = 0x0001;
	input->id.product = 0x1105;
	input->id.version = 0x0103;
	__set_bit(EV_REP, input->evbit);
	for (i = 0; i < ARRAY_SIZE(ct1105_bw_keymap); i++) {
		input_set_capability(input, EV_KEY, ct1105_bw_keymap[i].code);
		if (!ct1105_bw_keymap[i].gpio)
			continue;
		keys->gpio[i] = devm_gpiod_get(dev, ct1105_bw_keymap[i].gpio, GPIOD_IN);
		if (IS_ERR(keys->gpio[i]))
			return dev_err_probe(dev, PTR_ERR(keys->gpio[i]), "%s GPIO\n",
					     ct1105_bw_keymap[i].gpio);
	}
	err = input_register_device(input);
	if (err)
		return err;
	err = devm_add_action_or_reset(dev, ct1105_bw_keys_cancel, keys);
	if (err)
		return err;

	keys->down = ct1105_bw_keys_read(keys);
	keys->ignored = keys->down;

	err = devm_request_irq(dev, client->irq, ct1105_bw_keys_irq, edges,
			       dev_name(dev), keys);
	if (err)
		return dev_err_probe(dev, err, "interrupt\n");
	for (i = KEYS_MSP430; i < ARRAY_SIZE(ct1105_bw_keymap); i++) {
		irq = gpiod_to_irq(keys->gpio[i]);
		if (irq < 0)
			return dev_err_probe(dev, irq, "%s interrupt\n",
					     ct1105_bw_keymap[i].gpio);
		err = devm_request_irq(dev, irq, ct1105_bw_keys_irq, edges,
				       dev_name(dev), keys);
		if (err)
			return dev_err_probe(dev, err, "%s interrupt\n",
					     ct1105_bw_keymap[i].gpio);
	}
	/* Catch a change between the first read and the interrupt requests. */
	queue_delayed_work(system_freezable_wq, &keys->work,
			   msecs_to_jiffies(KEYS_SETTLE_MS));
	return 0;
}

static const struct of_device_id ct1105_bw_keys_of_match[] = {
	{ .compatible = "kaonmedia,ct1105-bw-keys" },
	{ }
};
MODULE_DEVICE_TABLE(of, ct1105_bw_keys_of_match);

static struct i2c_driver ct1105_bw_keys_driver = {
	.driver = {
		.name = "ct1105-bw-keys",
		.of_match_table = ct1105_bw_keys_of_match,
	},
	.probe = ct1105_bw_keys_probe,
};
module_i2c_driver(ct1105_bw_keys_driver);

MODULE_DESCRIPTION("KT table TV CT1105-BW front keys");
MODULE_LICENSE("GPL");
