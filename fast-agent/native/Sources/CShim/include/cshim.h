#include <sys/mman.h>
#include <fcntl.h>
#include <spawn.h>
#include <libproc.h>
// shm_open is variadic in C, which Swift cannot call directly.
static inline int osd_shm_open(const char *name, int oflag, mode_t mode) { return shm_open(name, oflag, mode); }
// Private libsystem call: a child spawned with this attribute becomes its own "responsible
// process", so macOS privacy (TCC) checks are made against the child's own code signature
// instead of the app that started the parent (Terminal, an IDE, Claude, ...).
int responsibility_spawnattrs_setdisclaim(posix_spawnattr_t *attrs, int disclaim);
