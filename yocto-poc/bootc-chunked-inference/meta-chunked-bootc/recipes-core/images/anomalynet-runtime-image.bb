require recipes-core/images/core-image-minimal.bb

inherit chunked-bootc

# The rootfs postprocess reads the deployed files, not the kernel RPMs.
do_rootfs[depends] += "virtual/kernel:do_deploy ${INITRAMFS_IMAGE}:do_image_complete"

IMAGE_INSTALL:append = " \
    ostree bootc kernel-modules \
    util-linux-mount util-linux-umount util-linux-unshare util-linux-sfdisk \
    e2fsprogs dosfstools \
    edge-inference-runtime edge-inference-service edge-device-agent edge-model-manager \
"
IMAGE_BASENAME ?= "anomalynet-runtime-image"
IMAGE_CLASSES += "chunked-bootc-oci chunked-bootc-chunkah"
IMAGE_FSTYPES += "oci"
CHUNKED_BOOTC_HYBRID ?= "1"
