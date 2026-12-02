/* Simulated kernel interfaces for the unmodified s2idle callback implementation. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

struct device { int unused; };
struct platform_device { struct device dev; };
struct gpio_device { int unused; };
struct gpio_chip { int unused; };
struct gpio_desc { int unused; };
struct device_node { int unused; };
struct irq_data { int unused; };
struct dev_pm_ops {
    int (*suspend_late)(struct device *);
    int (*suspend_noirq)(struct device *);
    int (*resume_early)(struct device *);
};
struct platform_driver {
    struct { const char *name; const struct dev_pm_ops *pm; } driver;
};

#define __init
#define __exit
#define MODULE_LICENSE(x)
#define MODULE_DESCRIPTION(x)
#define module_init(x)
#define module_exit(x)
#define dev_warn(...) ((void)0)
#define dev_err(...) ((void)0)
#define IS_ERR(x) ((uintptr_t)(x) >= (uintptr_t)-4095)
#define PTR_ERR(x) ((intptr_t)(x))
#define kfree(x) free(x)
#define IRQ_TYPE_EDGE_BOTH 3
#define IRQ_TYPE_EDGE_RISING 1
#define PM_SUSPEND_TO_IDLE 1

static int pm_suspend_target_state, trigger, level, wake_refs, changes;
static int reject_trigger, reject_wake, reject_disable;
static bool has_action, disabled, other_wake;
static const char *consumer;
static struct irq_data irq;
static struct gpio_chip chip;
static struct gpio_desc line;
static struct gpio_device controller;
static struct platform_device device;
static struct device_node tlmm_node;

static struct gpio_chip *gpio_device_get_chip(struct gpio_device *d) { return &chip; }
static char *gpiochip_dup_line_label(struct gpio_chip *c, unsigned offset)
{
    assert(c == &chip && offset == 66);
    return consumer ? strdup(consumer) : NULL;
}
static int gpiod_to_irq(struct gpio_desc *g) { assert(g == &line); return 302; }
static struct irq_data *irq_get_irq_data(int i) { assert(i == 302); return &irq; }
static int irq_has_action(int i) { return has_action; }
static int irqd_irq_disabled(struct irq_data *d) { return disabled; }
static int irqd_is_wakeup_set(struct irq_data *d) { return other_wake || wake_refs; }
static int irq_get_trigger_type(int i) { return trigger; }
static int gpiod_get_raw_value(struct gpio_desc *g) { return level; }
static int irq_set_irq_type(int i, int type)
{
    assert(i == 302);
    ++changes;
    if (type == reject_trigger)
        return -EIO;
    trigger = type;
    return 0;
}
static int enable_irq_wake(int i)
{
    ++changes;
    if (reject_wake)
        return -EIO;
    ++wake_refs;
    return 0;
}
static int disable_irq_wake(int i)
{
    assert(wake_refs == 1);
    ++changes;
    if (reject_disable)
        return -EIO;
    --wake_refs;
    return 0;
}
static bool of_machine_is_compatible(const char *compat) { return !strcmp(compat, "lenovo,tb710fu"); }
static struct device_node *of_find_node_by_path(const char *name) { return &tlmm_node; }
static bool of_device_is_compatible(struct device_node *n, const char *compat) { return true; }
static void of_node_put(struct device_node *n) {}
static struct device_node *of_fwnode_handle(struct device_node *n) { return n; }
static struct gpio_device *gpio_device_find_by_fwnode(struct device_node *n) { return &controller; }
static struct gpio_desc *gpio_device_get_desc(struct gpio_device *d, int offset) { return &line; }
static void gpio_device_put(struct gpio_device *d) {}
static bool gpiod_cansleep(struct gpio_desc *g) { return false; }
static struct platform_device *platform_create_bundle(struct platform_driver *d,
        int (*probe)(struct platform_device *), void *r, int nr, void *data, int size)
{
    int err = probe(&device);
    return err ? (struct platform_device *)(intptr_t)err : &device;
}
static void platform_device_unregister(struct platform_device *d) {}
static void platform_driver_unregister(struct platform_driver *d) {}

#include "tb_cover_wake.c"

static void verify_skipped(void)
{
    changes = 0;
    assert(cover_pm.suspend_late(&device.dev) == 0);
    assert(cover_pm.suspend_noirq(&device.dev) == 0);
    assert(cover_pm.resume_early(&device.dev) == 0);
    assert(changes == 0 && wake_refs == 0);
}

int main(void)
{
    const int both = IRQ_TYPE_EDGE_BOTH, rising_edge = IRQ_TYPE_EDGE_RISING;
    consumer = "tb710fu-cover-hall";
    has_action = true;
    trigger = both;
    pm_suspend_target_state = PM_SUSPEND_TO_IDLE;
    assert(cover_init() == 0);

    /* Cover was closed at entry, then opened after arming but before sleep. */
    assert(cover_pm.suspend_late(&device.dev) == 0);
    assert(trigger == rising_edge && wake_refs == 1);
    assert(cover_pm.suspend_noirq(&device.dev) == 0);
    level = 1;
    assert(cover_pm.suspend_noirq(&device.dev) == -EBUSY);
    assert(cover_pm.resume_early(&device.dev) == 0);
    assert(trigger == both && wake_refs == 0);

    /* A cover already open at entry does not veto sleep. */
    assert(cover_pm.suspend_late(&device.dev) == 0);
    assert(cover_pm.suspend_noirq(&device.dev) == 0);
    assert(cover_pm.resume_early(&device.dev) == 0);

    consumer = NULL;
    verify_skipped();
    consumer = "other-consumer";
    verify_skipped();
    consumer = "tb710fu-cover-hall";
    has_action = false;
    verify_skipped();
    has_action = true;
    disabled = true;
    verify_skipped();
    disabled = false;
    other_wake = true;
    verify_skipped();
    other_wake = false;
    trigger = rising_edge;
    verify_skipped();
    trigger = both;
    pm_suspend_target_state = 3;
    verify_skipped();
    pm_suspend_target_state = PM_SUSPEND_TO_IDLE;
    level = -EIO;
    verify_skipped();
    level = 1;

    reject_trigger = rising_edge;
    assert(cover_pm.suspend_late(&device.dev) == 0);
    assert(trigger == both && wake_refs == 0);
    reject_trigger = 0;
    reject_wake = 1;
    assert(cover_pm.suspend_late(&device.dev) == 0);
    assert(trigger == both && wake_refs == 0);
    reject_wake = 0;

    /* A failed restoration is retained and retried before the next arm. */
    assert(cover_pm.suspend_late(&device.dev) == 0);
    reject_trigger = both;
    assert(cover_pm.resume_early(&device.dev) == -EIO);
    assert(trigger == rising_edge && wake_refs == 0);
    assert(cover_pm.suspend_late(&device.dev) == -EIO);
    reject_trigger = 0;
    assert(cover_pm.suspend_late(&device.dev) == 0);
    reject_disable = 1;
    assert(cover_pm.resume_early(&device.dev) == -EIO);
    assert(trigger == both && wake_refs == 1);
    reject_disable = 0;
    cover_exit();
    assert(trigger == both && wake_refs == 0);
    return 0;
}
