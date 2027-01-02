// SPDX-License-Identifier: MIT
package direct

import (
	"os"
	"syscall"
)

func Uncached(*os.File) {}

// DropCached lets go of the synced pages of a file, so that reading back reads the stick.
func DropCached(f *os.File) {
	const dontNeed = 4 // POSIX_FADV_DONTNEED
	syscall.Syscall6(syscall.SYS_FADVISE64, f.Fd(), 0, 0, dontNeed, 0, 0)
}
