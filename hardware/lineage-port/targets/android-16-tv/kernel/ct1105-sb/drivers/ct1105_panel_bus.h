// SPDX-License-Identifier: GPL-2.0
/* CT1105-SB front controller. Only its two documented reads are supported.
 * This is a dedicated board interface, not a general-purpose I2C master.
 */
#ifndef CT1105_PANEL_BUS_H
#define CT1105_PANEL_BUS_H

#ifdef __KERNEL__
#include <linux/errno.h>
#else
#include <errno.h>
#endif

enum panel_wire { PANEL_SCL, PANEL_SDA };
enum panel_level { PANEL_INPUT = -1, PANEL_LOW, PANEL_HIGH };

struct panel_bus {
	int (*set)(struct panel_bus *bus, enum panel_wire pin, enum panel_level state);
	int (*get)(struct panel_bus *bus, enum panel_wire pin);
	void (*delay_us)(unsigned int usec);
};

static int panel_idle(struct panel_bus *bus)
{
	int clk = bus->get(bus, PANEL_SCL);
	int data = bus->get(bus, PANEL_SDA);

	if (clk < 0 || data < 0)
		return clk < 0 ? clk : data;
	return clk && data ? 0 : -EBUSY;
}

static int panel_release(struct panel_bus *bus)
{
	int data = bus->set(bus, PANEL_SDA, PANEL_INPUT);
	int clk = bus->set(bus, PANEL_SCL, PANEL_INPUT);

	return data ? data : clk;
}

/* Address ACK is the one clock where the panel can stretch SCL. The stock
 * driver spins here. Bound the wait and never drive against a held clock.
 */
static int panel_wait_ack_clock(struct panel_bus *bus)
{
	unsigned int n;
	int high;

	for (n = 0; n < 500; n++) {
		high = bus->get(bus, PANEL_SCL);
		if (high < 0)
			return high;
		if (high)
			return 0;
		bus->delay_us(4);
	}
	return -ETIMEDOUT;
}

/* The original Android GPIO-I2C ioctl takes the direct read path when the
 * register length is zero. Never send a write address, command or register.
 * Use the board's driven transmit levels only in master-owned phases.
 */
static int panel_transfer(struct panel_bus *bus, unsigned char *bytes, unsigned int len)
{
	const unsigned int address = (0x0a << 1) | 1;
	unsigned int i;
	int bit, err, sample, release_err, read_err = 0;

	if (!bytes || (len != 2 && len != 5))
		return -EINVAL;
#define DRIVE(line, level) do { \
	err = bus->set(bus, PANEL_##line, PANEL_##level); \
	if (err) \
		goto release; \
} while (0)

	err = panel_idle(bus);
	if (err)
		goto release;
	bus->delay_us(2);
	DRIVE(SDA, HIGH);
	DRIVE(SCL, HIGH);
	bus->delay_us(2);
	DRIVE(SDA, LOW);
	bus->delay_us(54);
	for (bit = 7; bit >= 0; bit--) {
		DRIVE(SCL, LOW);
		bus->delay_us(2);
		if (address & (1U << bit))
			DRIVE(SDA, HIGH);
		else
			DRIVE(SDA, LOW);
		bus->delay_us(2);
		DRIVE(SCL, HIGH);
		bus->delay_us(4);
	}

	/* The read bit was high. Release SDA before the device can ACK. */
	DRIVE(SDA, INPUT);
	DRIVE(SCL, LOW);
	bus->delay_us(8);
	DRIVE(SCL, INPUT);
	err = panel_wait_ack_clock(bus);
	if (err)
		goto release;
	bus->delay_us(2);
	sample = bus->get(bus, PANEL_SDA);
	bus->delay_us(2);
	if (sample != 0)
		read_err = sample < 0 ? sample : -ENXIO;
	DRIVE(SCL, LOW);
	if (read_err)
		goto stop;

	for (i = 0; i < len; i++) {
		unsigned char value = 0;

		bus->delay_us(50);
		for (bit = 7; bit >= 0; bit--) {
			bus->delay_us(6);
			DRIVE(SCL, HIGH);
			bus->delay_us(2);
			sample = bus->get(bus, PANEL_SDA);
			if (sample < 0) {
				err = sample;
				goto release;
			}
			value |= sample << bit;
			bus->delay_us(2);
			DRIVE(SCL, LOW);
		}
		bytes[i] = value;
		bus->delay_us(2);
		if (i + 1 == len)
			DRIVE(SDA, HIGH);
		else
			DRIVE(SDA, LOW);
		bus->delay_us(2);
		DRIVE(SCL, HIGH);
		bus->delay_us(i + 1 == len ? 4 : 6);
		DRIVE(SCL, LOW);
		bus->delay_us(2);
		DRIVE(SDA, INPUT);
	}
stop:
	/* A NACK still needs a STOP. Preserve the original read error. */
	DRIVE(SDA, LOW);
	bus->delay_us(2);
	DRIVE(SCL, HIGH);
	bus->delay_us(2);
	DRIVE(SDA, HIGH);
	bus->delay_us(2);
release:
	release_err = panel_release(bus);
	if (read_err)
		return read_err;
	if (!err && !release_err) {
		bus->delay_us(4);
		return panel_idle(bus);
	}
	return err ? err : release_err;
#undef DRIVE
}

/* The version is in bytes 2..4. A floating or stuck bus must never be
 * allowed to turn an unsolicited sample into a power-button event.
 */
static int panel_identify(struct panel_bus *bus)
{
	unsigned char data[5];
	int err = panel_transfer(bus, data, sizeof(data));

	if (err)
		return err;
	if ((!data[2] && !data[3] && !data[4]) ||
	    (data[2] == 0xff && data[3] == 0xff && data[4] == 0xff))
		return -ENODEV;
	return 0;
}

static int panel_key_id(struct panel_bus *bus)
{
	unsigned char data[2];
	int err = panel_transfer(bus, data, sizeof(data));

	return err ? err : data[1];
}
#endif
