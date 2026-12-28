// SPDX-License-Identifier: GPL-2.0-only
/*
 * Rear HDMI on CT1105-SB. Android continues scanning the same logical
 * primary. One privileged controller owns the physical route, EDID, timing
 * and confirmation lease. Loading this driver must not change the display.
 */
#include <linux/compat.h>
#include <linux/fs.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/platform_device.h>
#include <linux/uaccess.h>
#include <linux/workqueue.h>
#include "ct1105_hdmi.h"
#include "ct1105_hdmi_link.h"
#include "ct1105_hdmi_modes.h"
#include "ct1105_hdmi_edid.h"

#define CT_TRIAL_TIME (15 * HZ)
#define CT_HEARTBEAT (10 * HZ)

struct ct_output {
	struct ct_hdmi_link link;
	struct ct_hdmi_modes timing;
	struct ct_hdmi_state state;
	u8 edid[CT_HDMI_EDID_MAX];
	unsigned long expire, heartbeat;
	u32 sequence;
	bool restoring;
};

static DEFINE_MUTEX(output_lock);
static struct ct_output *output;
static struct file *owner;
static void ct_check_link(struct work_struct *work);
static DECLARE_DELAYED_WORK(watchdog, ct_check_link);

/* Restoration is idempotent, including after a failed partial transition. */
static int ct_lcd(struct ct_output *out, int reason)
{
	int timing = ct_modes_restore(&out->timing);
	/* Never feed a half-programmed mode to the LCD scaler. */
	int route = timing ? 0 : ct_hdmi_route(&out->link, false);

	out->restoring = timing || route;
	out->state = (struct ct_hdmi_state){
		.physical = 0xffff, .error = out->restoring ? -EIO : reason,
	};
	if (out->restoring)
		mod_delayed_work(system_wq, &watchdog, HZ);
	return out->state.error;
}

static void ct_expire(struct ct_output *out)
{
	struct ct_hdmi_state *state = &out->state;

	if (!state->vic)
		return;
	if (!ct_hdmi_connected(&out->link))
		ct_lcd(out, -ENOLINK);
	else if ((state->trial && time_after_eq(jiffies, out->expire)) ||
		 time_after_eq(jiffies, out->heartbeat))
		ct_lcd(out, -ETIMEDOUT);
}

static void ct_check_link(struct work_struct *work)
{
	mutex_lock(&output_lock);
	if (output) {
		if (output->restoring)
			ct_lcd(output, -EIO);
		else
			ct_expire(output);
		if (output->state.vic)
			schedule_delayed_work(&watchdog, msecs_to_jiffies(250));
	}
	mutex_unlock(&output_lock);
}

static int ct_try_mode(struct ct_output *out, u32 requested)
{
	struct ct_hdmi_sink sink;
	u32 allowed = ct_modes_supported(&out->timing);
	u32 vic;
	int ret;

	if (out->restoring || out->state.trial)
		return -EBUSY;
	if (requested && (requested >= 32 || !(allowed & BIT(requested))))
		return -EINVAL;
	ret = ct_hdmi_route(&out->link, true);
	if (ret)
		return ct_lcd(out, ret);
	ret = ct_hdmi_read_edid(&out->link, out->edid, sizeof(out->edid));
	if (ret < 0)
		return ct_lcd(out, ret);
	ret = ct_parse_edid(out->edid, ret, allowed, &sink);
	if (ret)
		return ct_lcd(out, ret);
	vic = requested ?: sink.preferred;
	if (!(sink.modes & BIT(vic)))
		return ct_lcd(out, -EOPNOTSUPP);
	ret = ct_modes_set(&out->timing, vic);
	if (ret || !ct_hdmi_connected(&out->link))
		return ct_lcd(out, ret ?: -ENOLINK);

	if (!++out->sequence)
		out->sequence++;
	out->state = (struct ct_hdmi_state){
		.vic = vic, .automatic = !requested, .supported = sink.modes,
		.physical = sink.address, .trial = out->sequence,
	};
	out->expire = jiffies + CT_TRIAL_TIME;
	out->heartbeat = jiffies + CT_HEARTBEAT;
	mod_delayed_work(system_wq, &watchdog, msecs_to_jiffies(250));
	return 0;
}

static int ct_command(struct ct_output *out, unsigned int cmd, u32 value,
		      struct ct_hdmi_state *result)
{
	unsigned long now;

	ct_expire(out);
	switch (cmd) {
	case CT_HDMI_TRY:
		return ct_try_mode(out, value);
	case CT_HDMI_KEEP:
		if (!value || value != out->state.trial)
			return -ESTALE;
		out->state.trial = 0;
		return 0;
	case CT_HDMI_LCD:
		return ct_lcd(out, 0);
	case CT_HDMI_STATUS:
		now = jiffies;
		out->heartbeat = now + CT_HEARTBEAT;
		*result = out->state;
		if (result->trial && time_before(now, out->expire))
			result->seconds = DIV_ROUND_UP(out->expire - now, HZ);
		return 0;
	default:
		return -ENOTTY;
	}
}

static long ct_ioctl(struct file *file, unsigned int cmd, unsigned long arg)
{
	void __user *ptr = (void __user *)arg;
	struct ct_hdmi_state result;
	u32 value = 0;
	int ret = -ENODEV;

	if ((cmd == CT_HDMI_TRY || cmd == CT_HDMI_KEEP) && get_user(value, (u32 __user *)ptr))
		return -EFAULT;
	mutex_lock(&output_lock);
	if (output && owner == file)
		ret = ct_command(output, cmd, value, &result);
	mutex_unlock(&output_lock);
	if (!ret && cmd == CT_HDMI_STATUS && copy_to_user(ptr, &result, sizeof(result)))
		return -EFAULT;
	return ret;
}

static int ct_open(struct inode *inode, struct file *file)
{
	int ret = 0;

	mutex_lock(&output_lock);
	if (!output)
		ret = -ENODEV;
	else if (owner)
		ret = -EBUSY;
	else
		owner = file;
	mutex_unlock(&output_lock);
	return ret;
}

static int ct_release(struct inode *inode, struct file *file)
{
	mutex_lock(&output_lock);
	if (file == owner) {
		if (output && (output->state.vic || output->restoring))
			ct_lcd(output, 0);
		owner = NULL;
	}
	mutex_unlock(&output_lock);
	return 0;
}

static const struct file_operations ct_fops = {
	.owner = THIS_MODULE,
	.open = ct_open,
	.release = ct_release,
	.unlocked_ioctl = ct_ioctl,
	.compat_ioctl = compat_ptr_ioctl,
};

static struct miscdevice ct_control = {
	.minor = MISC_DYNAMIC_MINOR,
	.name = "ct1105-hdmi",
	.mode = 0600,
	.fops = &ct_fops,
};

int ct_hdmi_register(struct device *dev, void *data, int (*resize)(void *, bool))
{
	struct ct_output *out = devm_kzalloc(dev, sizeof(*out), GFP_KERNEL);
	int ret;

	if (!out)
		return -ENOMEM;
	ret = ct_hdmi_link_init(dev, &out->link);
	if (ret)
		return ret;
	/* Never adopt an already external or unknown firmware state. */
	if (ct_hdmi_external(&out->link))
		return -EBUSY;
	ret = ct_modes_init(dev, &out->timing, out->link.tx);
	if (ret)
		return ret;
	out->timing.data = data;
	out->timing.resize = resize;
	out->state.physical = 0xffff;
	ct_control.parent = dev;
	ret = misc_register(&ct_control);
	if (!ret) {
		mutex_lock(&output_lock);
		output = out;
		mutex_unlock(&output_lock);
		dev_info(dev, "HDMI route available (VIC mask %#x)\n",
			 (unsigned int)ct_modes_supported(&out->timing));
	}
	return ret;
}

void ct_hdmi_unregister(struct device *dev)
{
	mutex_lock(&output_lock);
	if (!output || dev != ct_control.parent) {
		mutex_unlock(&output_lock);
		return;
	}
	if (output->state.vic || output->restoring)
		ct_lcd(output, 0);
	output = NULL;
	owner = NULL;
	mutex_unlock(&output_lock);
	cancel_delayed_work_sync(&watchdog);
	misc_deregister(&ct_control);
}

#ifdef MODULE
/* Current #35 kernel has no resize callback. Restrict it to 1080 timings. */
static int __init ct_probe(struct platform_device *pdev)
{
	return ct_hdmi_register(&pdev->dev, NULL, NULL);
}

static void ct_remove(struct platform_device *pdev)
{
	ct_hdmi_unregister(&pdev->dev);
}

static struct platform_device *ct_device;
static struct platform_driver ct_driver = {
	.driver = { .name = "ct1105-hdmi", .suppress_bind_attrs = true },
	.remove = ct_remove,
};

static int __init ct_init(void)
{
	ct_device = platform_create_bundle(&ct_driver, ct_probe, NULL, 0, NULL, 0);
	return PTR_ERR_OR_ZERO(ct_device);
}

static void __exit ct_exit(void)
{
	platform_device_unregister(ct_device);
	platform_driver_unregister(&ct_driver);
}
module_init(ct_init);
module_exit(ct_exit);
#endif
MODULE_DESCRIPTION("CT1105-SB rear HDMI route, EDID and output timing");
MODULE_LICENSE("GPL");
