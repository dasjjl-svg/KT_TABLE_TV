// SPDX-License-Identifier: MIT

//go:build !darwin && !linux

package direct

import "os"

// On Windows the data may come back from the file cache; the write itself was flushed to the stick.
func Uncached(*os.File)   {}
func DropCached(*os.File) {}
