SUMMARY = "Digest-pinned model provisioning for the split AnomalyNet runtime"
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

# build-anomalynet-runtime.sh stages the same OCI tooling used by CI into files/.
SRC_URI = "file://edge-model.py file://model-oci.py file://validate-oci-model.py \
           file://edge-model-recover.service file://split-model.conf"
S = "${WORKDIR}"
inherit systemd
SYSTEMD_SERVICE:${PN} = "edge-model-recover.service"
RDEPENDS:${PN} = "edge-inference-service python3-core python3-compression \
                  python3-fcntl python3-io python3-json python3-math \
                  python3-netclient python3-crypt python3-shell ca-certificates"

do_install() {
    install -d ${D}${libexecdir}/edge-model ${D}${bindir}
    install -m 0755 ${WORKDIR}/edge-model.py ${D}${libexecdir}/edge-model/
    install -m 0644 ${WORKDIR}/model-oci.py ${WORKDIR}/validate-oci-model.py ${D}${libexecdir}/edge-model/
    ln -s ../libexec/edge-model/edge-model.py ${D}${bindir}/edge-model
    install -D -m 0644 ${WORKDIR}/edge-model-recover.service ${D}${systemd_system_unitdir}/edge-model-recover.service
    install -D -m 0644 ${WORKDIR}/split-model.conf ${D}${systemd_system_unitdir}/edge-inference.service.d/split-model.conf
}

FILES:${PN} += "${systemd_system_unitdir}/edge-inference.service.d/split-model.conf"
