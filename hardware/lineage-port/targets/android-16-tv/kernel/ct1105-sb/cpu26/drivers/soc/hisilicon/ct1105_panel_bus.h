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

/* Keep the two observations separate. In particular a failed SDA check
 * while SCL is deliberately low says nothing about the clock rise time.
 */
static int panel_low_mask(struct panel_bus *bus)
{
	int clk = bus->get(bus, PANEL_SCL);
	int data = bus->get(bus, PANEL_SDA);

	if (clk < 0 || data < 0)
		return clk < 0 ? clk : data;
	return (!clk << PANEL_SCL) | (!data << PANEL_SDA);
}

static int panel_idle(struct panel_bus *bus)
{
	int mask = panel_low_mask(bus);

	return mask > 0 ? -EBUSY : mask;
}

static int panel_release(struct panel_bus *bus)
{
	int data = bus->set(bus, PANEL_SDA, PANEL_INPUT);
	int clk = bus->set(bus, PANEL_SCL, PANEL_INPUT);

	return data ? data : clk;
}

/* The shared LED/MCU bus must never be driven high. A released line can
 * remain low for hundreds of milliseconds on some units. Do not turn
 * that into an address ACK or read a frame until both lines recover.
 */
static int panel_low(struct panel_bus *bus, enum panel_wire pin)
{
	int ret = bus->set(bus, pin, PANEL_LOW);

	if (ret)
		return ret;
	bus->delay_us(2);
	ret = bus->get(bus, pin);
	return ret < 0 ? ret : (ret ? -EIO : 0);
}

static int panel_raise(struct panel_bus *bus, enum panel_wire pin, unsigned int *budget)
{
	int ret = bus->set(bus, pin, PANEL_INPUT);

	if (ret)
		return ret;
	/* SDA must rise within the setup interval used for incoming data.
	 * A slow passive rise could otherwise turn valid bits into zeros.
	 * Clock stretching shares one budget across the entire transfer.
	 */
	if (pin == PANEL_SDA) {
		bus->delay_us(4);
		ret = bus->get(bus, pin);
		return ret < 0 ? ret : (ret ? 0 : -ETIMEDOUT);
	}
	for (;;) {
		ret = bus->get(bus, pin);
		if (ret)
			return ret < 0 ? ret : 0;
		if (--(*budget) == 0)
			return -ETIMEDOUT;
		bus->delay_us(4);
	}
}

static int panel_sample(struct panel_bus *bus)
{
	int v, again;

	bus->delay_us(2);
	v = bus->get(bus, PANEL_SDA);
	bus->delay_us(2);
	again = bus->get(bus, PANEL_SDA);
	if (v < 0)
		return v;
	if (again < 0)
		return again;
	return v == again ? v : -EIO;
}

static int panel_clock_high(struct panel_bus *bus)
{
	int clock = bus->get(bus, PANEL_SCL);

	return clock < 0 ? clock : (clock ? 0 : -EIO);
}

/* Direct reads only. There is no register byte before the read address. */
static int panel_transfer(struct panel_bus *bus, unsigned char *bytes, unsigned int len)
{
	const unsigned int address = (0x0a << 1) | 1;
	unsigned char frame[5];
	unsigned int i, budget = 500;
	int bit, err, sample, release_err, read_err = 0;

	if (!bytes || (len != 2 && len != 5))
		return -EINVAL;
#define PANEL_TRY(op) do { err = (op); if (err) goto release; } while (0)
#define LOW(line) PANEL_TRY(panel_low(bus, PANEL_##line))
#define FLOAT_LINE(line) PANEL_TRY(bus->set(bus, PANEL_##line, PANEL_INPUT))
#define RAISE(line) PANEL_TRY(panel_raise(bus, PANEL_##line, &budget))

	PANEL_TRY(panel_idle(bus));
	/* Test pull-ups before START, with SDA changing only at SCL low. */
	LOW(SCL);
	bus->delay_us(6);
	LOW(SDA);
	bus->delay_us(6);
	RAISE(SDA);
	bus->delay_us(6);
	RAISE(SCL);
	bus->delay_us(6);
	PANEL_TRY(panel_idle(bus));
	LOW(SDA);
	bus->delay_us(54);
	for (bit = 7; bit >= 0; bit--) {
		LOW(SCL);
		bus->delay_us(2);
		if (address & (1U << bit))
			RAISE(SDA);
		else
			LOW(SDA);
		bus->delay_us(6);
		RAISE(SCL);
		bus->delay_us(6);
	}
	/* The read bit was already high impedance before the eighth fall. */
	LOW(SCL);
	bus->delay_us(8);
	RAISE(SCL);
	sample = panel_sample(bus);
	if (sample < 0) {
		/* A bad ACK sample is ambiguous. With a real ACK, dropping
		 * SCL starts the status byte, usually with a zero. An early
		 * STOP then leaves the target holding SDA. Recheck without
		 * a clock edge. A confirmed ACK permits draining one byte
		 * before NACK and STOP, never delivery of this frame.
		 */
		read_err = sample;
		PANEL_TRY(panel_clock_high(bus));
		sample = panel_sample(bus);
	} else if (sample) {
		read_err = -ENXIO;
	}
	PANEL_TRY(panel_clock_high(bus));
	LOW(SCL);
	if (sample)
		goto stop;
	for (i = 0; i < len; i++) {
		unsigned char value = 0;

		bus->delay_us(50);
		for (bit = 7; bit >= 0; bit--) {
			bus->delay_us(6);
			RAISE(SCL);
			/* Once the read address is acknowledged, the transmitter
			 * can hold a zero until the next falling edge. On a bad
			 * sample, finish only this byte, NACK and STOP. Never
			 * clock an idle/busy bus or guess past a clock fault.
			 */
			if (read_err) {
				bus->delay_us(4);
			} else {
				sample = panel_sample(bus);
				if (sample < 0)
					read_err = sample;
				else
					value |= sample << bit;
			}
			PANEL_TRY(panel_clock_high(bus));
			LOW(SCL);
		}
		frame[i] = value;
		bus->delay_us(2);
		if (read_err || i + 1 == len)
			RAISE(SDA);
		else
			LOW(SDA);
		bus->delay_us(6);
		RAISE(SCL);
		bus->delay_us(6);
		LOW(SCL);
		bus->delay_us(2);
		FLOAT_LINE(SDA);
		if (read_err)
			break;
	}
stop:
	LOW(SDA);
	bus->delay_us(6);
	RAISE(SCL);
	bus->delay_us(6);
	RAISE(SDA);
	bus->delay_us(6);
release:
	release_err = panel_release(bus);
	if (release_err)
		panel_release(bus);
	if (read_err || err || release_err)
		return read_err ? read_err : (err ? err : release_err);
	err = panel_idle(bus);
	if (!err)
		for (i = 0; i < len; i++)
			bytes[i] = frame[i];
	return err;
#undef RAISE
#undef FLOAT_LINE
#undef LOW
#undef PANEL_TRY
}

/* The five-byte response already contains the key bitmap at byte 1.
 * Validate the binary YY MM DD before using even that first key.
 */
static int panel_version_key(struct panel_bus *bus, unsigned int *version)
{
	static const unsigned char days[] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
	unsigned char data[5];
	unsigned int max_day, date;
	int err = panel_transfer(bus, data, sizeof(data));

	if (err)
		return err;
	if (!data[0] || data[0] == 0xff ||
	    data[2] > 99 || !data[3] || data[3] > 12)
		return -ENODEV;
	max_day = days[data[3] - 1] + (data[3] == 2 && !(data[2] % 4));
	if (!data[4] || data[4] > max_day)
		return -ENODEV;
	/* The TX index in the shipping MCU resets on STOP. Without the
	 * date, a shifted YY/MM can look like status 0x12 and key 4.
	 */
	date = (data[2] << 16) | (data[3] << 8) | data[4];
	if (*version && *version != date)
		return -EBADMSG;
	*version = date;
	return data[1];
}

static inline int panel_identify(struct panel_bus *bus)
{
	unsigned int version = 0;
	int id = panel_version_key(bus, &version);

	return id < 0 ? id : 0;
}

/* First real request after boot or link loss. A sampled idle HIGH alone
 * does not prove a pull-up works. Test SCL independently with SDA left
 * untouched before allowing the two-wire setup check in panel_transfer.
 */
static inline int panel_probe_key(struct panel_bus *bus, int *clock_error,
				  unsigned int *version)
{
	unsigned int budget = 500;
	int err, released;

	*clock_error = 0;
	err = panel_idle(bus);
	if (err)
		return err;
	err = panel_low(bus, PANEL_SCL);
	if (!err) {
		bus->delay_us(6);
		err = panel_raise(bus, PANEL_SCL, &budget);
	}
	if (err) {
		released = panel_release(bus);
		if (released)
			panel_release(bus);
		*clock_error = err;
		return err;
	}
	bus->delay_us(6);
	return panel_version_key(bus, version);
}

/* The original two-byte transaction remains available for host tests. */
static inline int panel_key_id(struct panel_bus *bus)
{
	unsigned char data[2];
	int err = panel_transfer(bus, data, sizeof(data));

	if (err)
		return err;
	/* The shipping MCU boots with status 02. A blank or floating
	 * response is not a valid key frame, even if a key bit survived.
	 */
	if (!data[0] || data[0] == 0xff)
		return -EBADMSG;
	return data[1];
}
#endif
