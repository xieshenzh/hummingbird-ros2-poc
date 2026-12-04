require recipes-core/images/core-image-minimal.bb

inherit chunked-bootc bootc-inference-image

# The rootfs postprocess copies the deployed boot assets into the image.
do_rootfs[depends] += "virtual/kernel:do_deploy ${@d.getVar('INITRAMFS_IMAGE') + ':do_image_complete' if d.getVar('INITRAMFS_IMAGE') else ''}"

# Keep the target self-contained for native bootc installation. These are
# runtime components of the image contract; the raw-image step must not copy
# host/Fedora binaries or install ad-hoc compatibility stubs.
IMAGE_INSTALL:append = " \
    ostree \
    bootc \
    kernel-modules \
    util-linux-mount \
    util-linux-umount \
    util-linux-unshare \
    util-linux-sfdisk \
    e2fsprogs \
    dosfstools \
"
IMAGE_BASENAME ?= "generic-inference-bootc-image"
IMAGE_CLASSES += "chunked-bootc-oci chunked-bootc-chunkah"
IMAGE_FSTYPES += "oci"
CHUNKED_BOOTC_HYBRID ?= "1"
