// SPDX-License-Identifier: MIT
// Package direct keeps written data out of the PC's file cache, so that reading back reads the stick.
package direct

import (
	"os"
	"syscall"
)

// Uncached asks the system to go past its file cache, so that reading back reads the stick.
func Uncached(f *os.File) { syscall.Syscall(syscall.SYS_FCNTL, f.Fd(), syscall.F_NOCACHE, 1) }

func DropCached(*os.File) {}
