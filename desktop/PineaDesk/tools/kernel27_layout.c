// Compile to assembly only. This is never loaded as a kernel module.
#include <linux/kbuild.h>
#include <linux/mm.h>
#include <linux/cgroup.h>
#include <linux/sched.h>
int pinea_layout(void);
int pinea_layout(void) {
    DEFINE(PINEA_PAGE, sizeof(struct page));
    DEFINE(PINEA_TASK, sizeof(struct task_struct));
    DEFINE(PINEA_MM, sizeof(struct mm_struct));
    DEFINE(PINEA_CSS, sizeof(struct css_set));
    DEFINE(PINEA_GROUP, sizeof(struct cgroup));
    DEFINE(PINEA_PAGE_REF, offsetof(struct page, _refcount));
    DEFINE(PINEA_TASK_DL, offsetof(struct task_struct, dl));
    DEFINE(PINEA_TASK_COMM, offsetof(struct task_struct, comm));
    return 0;
}
