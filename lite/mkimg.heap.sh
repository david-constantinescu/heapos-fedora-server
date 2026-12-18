# HeapOS Lite profile for Alpine's mkimage (copied into aports/scripts by build.sh).
profile_heap() {
	profile_standard
	profile_abbrev="heap"
	title="HeapOS Lite"
	desc="HeapOS for very old computers: Alpine, labwc and the HeapOS apps."
	arch="x86_64 x86"
	kernel_flavors="lts"
	kernel_cmdline="console=tty0 quiet"
	hostname="heaplite"
	apkovl="aports/scripts/genapkovl-heap.sh"
	apks="$apks $(grep -v '^#' /home/build/packages.txt | tr '\n' ' ')"
}
