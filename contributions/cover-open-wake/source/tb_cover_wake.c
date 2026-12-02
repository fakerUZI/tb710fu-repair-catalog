// SPDX-License-Identifier: GPL-2.0-only
/* Use the Hall daemon's existing TLMM edge interrupt as an s2idle wake IRQ. */
#include <linux/gpio/consumer.h>
#include <linux/gpio/driver.h>
#include <linux/interrupt.h>
#include <linux/irq.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/slab.h>
#include <linux/suspend.h>

#define HALL_LINE 66
static struct gpio_device *tlmm;
static struct gpio_desc *hall;
static struct platform_device *pdev;
static int hall_irq;
static bool rising, armed, was_closed;

static int check_line(void)
{
	struct gpio_chip *chip = gpio_device_get_chip(tlmm);
	struct irq_data *data;
	char *owner;
	int irq;
	bool expected;

	if (!chip)
		return -ENODEV;
	owner = gpiochip_dup_line_label(chip, HALL_LINE);
	if (IS_ERR(owner))
		return PTR_ERR(owner);
	expected = owner && !strcmp(owner, "tb710fu-cover-hall");
	kfree(owner);
	if (!expected)
		return -EBUSY;
	irq = gpiod_to_irq(hall);
	if (irq <= 0)
		return irq ?: -ENXIO;
	data = irq_get_irq_data(irq);
	if (!data || !irq_has_action(irq) || irqd_irq_disabled(data) ||
	    irqd_is_wakeup_set(data) || irq_get_trigger_type(irq) != IRQ_TYPE_EDGE_BOTH)
		return -EBUSY;
	hall_irq = irq;
	return 0;
}

static int restore_irq(struct device *dev)
{
	int error = 0;

	if (armed) {
		error = disable_irq_wake(hall_irq);
		if (!error)
			armed = false;
	}
	if (rising) {
		int ret = irq_set_irq_type(hall_irq, IRQ_TYPE_EDGE_BOTH);

		if (!ret)
			rising = false;
		else if (!error)
			error = ret;
	}
	if (error)
		dev_err(dev, "cannot fully restore Hall IRQ: %d\n", error);
	return error;
}

static int arm_for_sleep(struct device *dev)
{
	int ret, value;

	if (pm_suspend_target_state != PM_SUSPEND_TO_IDLE)
		return 0;
	if (restore_irq(dev))
		return -EIO;
	ret = check_line();
	if (ret) {
		dev_warn(dev, "Hall IRQ in use or unavailable (%d), skipping cover wake\n", ret);
		return 0;
	}
	value = gpiod_get_raw_value(hall);
	if (value < 0)
		return 0;
	was_closed = !value;
	ret = irq_set_irq_type(hall_irq, IRQ_TYPE_EDGE_RISING);
	if (!ret) {
		rising = true;
		ret = enable_irq_wake(hall_irq);
	}
	if (ret) {
		dev_warn(dev, "cannot arm opening edge (%d)\n", ret);
		return restore_irq(dev);
	}
	armed = true;
	return 0;
}

/* Opening between the edge change and suspend_device_irqs() can already have
 * reached the normal cdev handler. In that case keep the tablet awake. */
static int check_opened(struct device *dev)
{
	return armed && was_closed && gpiod_get_raw_value(hall) > 0 ? -EBUSY : 0;
}

static const struct dev_pm_ops cover_pm = {
	.suspend_late = arm_for_sleep,
	.suspend_noirq = check_opened,
	.resume_early = restore_irq,
};

static int cover_probe(struct platform_device *device)
{
	return check_line();
}

static struct platform_driver cover_driver = {
	.driver = { .name = "tb-cover-wake", .pm = &cover_pm },
};

static int __init cover_init(void)
{
	struct device_node *node;
	int ret;

	if (!of_machine_is_compatible("lenovo,tb710fu"))
		return -ENODEV;
	node = of_find_node_by_path("/soc@0/pinctrl@f100000");
	if (!node || !of_device_is_compatible(node, "qcom,sm8650-tlmm")) {
		of_node_put(node);
		return -ENODEV;
	}
	tlmm = gpio_device_find_by_fwnode(of_fwnode_handle(node));
	of_node_put(node);
	if (!tlmm)
		return -ENODEV;
	hall = gpio_device_get_desc(tlmm, HALL_LINE);
	if (IS_ERR(hall) || gpiod_cansleep(hall)) {
		ret = IS_ERR(hall) ? PTR_ERR(hall) : -EINVAL;
		goto put;
	}
	pdev = platform_create_bundle(&cover_driver, cover_probe, NULL, 0, NULL, 0);
	if (!IS_ERR(pdev))
		return 0;
	ret = PTR_ERR(pdev);
put:
	gpio_device_put(tlmm);
	return ret;
}

static void __exit cover_exit(void)
{
	restore_irq(&pdev->dev);
	platform_device_unregister(pdev);
	platform_driver_unregister(&cover_driver);
	gpio_device_put(tlmm);
}
module_init(cover_init);
module_exit(cover_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("TB710FU s2idle wake on opening the GPIO66 flip cover");
