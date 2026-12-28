# HeapOS Lite profile for Alpine's mkimage (copied into aports/scripts by build.sh).
profile_heap() {
	profile_standard
	profile_abbrev="heap"
	title="HeapOS Lite"
	desc="HeapOS for very old computers: Alpine, labwc and the HeapOS apps."
	arch="x86_64 x86"
	kernel_flavors="lts"
	kernel_cmdline="console=tty0 console=ttyS0,115200 root_size=90%"
	hostname="heaplite"
	apkovl="genapkovl-heap.sh"
	apks="$apks $(cat /home/build/packages.txt /home/build/packages-extra.txt /home/build/packages-install.txt | grep -v '^#' | tr '\n' ' ') linux-lts linux-firmware-none"
}
