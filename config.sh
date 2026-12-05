#!/bin/bash

set -euxo pipefail
umask 022
# KIWI preserves overlay directory modes, which Git does not track.
python3 /usr/share/gravity-image-test/image-permissions.py --repair

#======================================
# Functions...
#--------------------------------------
test -f /.kconfig && . /.kconfig
test -f /.profile && . /.profile

#======================================
# Greeting...
#--------------------------------------
echo "Configure image: [$kiwi_iname]-[$kiwi_profiles]..."

#======================================
# Set SELinux booleans
#--------------------------------------
## Fixes KDE Plasma, see rhbz#2058657
setsebool -P selinuxuser_execmod 1

#======================================
# Clear machine specific configuration
#--------------------------------------
## Clear machine-id on pre generated images
rm -f /etc/machine-id
echo 'uninitialized' > /etc/machine-id
## remove random seed, the newly installed instance should make its own
rm -f /var/lib/systemd/random-seed

#======================================
# Configure grub correctly
#--------------------------------------
## Disable submenus to match Fedora
echo "GRUB_DISABLE_SUBMENU=true" >> /etc/default/grub
## Disable recovery entries to match Fedora
echo "GRUB_DISABLE_RECOVERY=true" >> /etc/default/grub
## Disable OS prober. OS selection on apple silicon systems has to go through
## the native startup disk selection
echo "GRUB_DISABLE_OS_PROBER=true" >> /etc/default/grub

if [[ "$kiwi_profiles" == *"-Desktop"* ]]; then
	## Enable menu_auto_hide to match Fedora anaconda installs
	## Set boot_success to avoid displaying the grub menu on first boot
	grub2-editenv /boot/grub2/grubenv set menu_auto_hide=1 boot_indeterminate=1
fi

#======================================
# Delete & lock the root user password
#--------------------------------------
passwd -d root
passwd -l root

#======================================
# Setup default services
#--------------------------------------

## Enable persistent journal
mkdir -p /var/log/journal

## Ensure NTP clock sync is enabled on boot (critical on boards without an RTC)
systemctl enable chronyd.service

#======================================
# Setup firstboot initial setup
#--------------------------------------

if [[ "$kiwi_profiles" != *"GNOME"* ]] && [[ "$kiwi_profiles" != *"KDE"* ]]; then
	## Enable initial-setup
	systemctl enable initial-setup.service
	## Switch to tty7 before Sway starts so wlroots sees an active logind session
	mkdir -p /etc/systemd/system/initial-setup.service.d
	cat > /etc/systemd/system/initial-setup.service.d/10-gravity-vt7.conf << 'EOF'
[Service]
ExecStartPre=/usr/bin/chvt 7
EOF
	## Enable reconfig mode
	touch /etc/reconfigSys
fi

## Enable extras install on firstboot; this will only run if the extras are
## actually present (and self disable afterwards)
systemctl enable gravity-extras-firstboot.service

#======================================
# Setup default target
#--------------------------------------
if [[ "$kiwi_profiles" == *"GNOME"* ]] || [[ "$kiwi_profiles" == *"KDE"* ]] || [[ "$kiwi_profiles" == *"Sway"* ]]; then
	systemctl set-default graphical.target
else
	systemctl set-default multi-user.target
fi
if [[ "$kiwi_profiles" == *"GNOME"* ]]; then
    systemctl enable gdm.service
fi
if [[ "$kiwi_profiles" == *"Sway"* ]]; then
    systemctl enable sddm.service
fi

#======================================
# Import GPG keys
#--------------------------------------

releasever=$(rpm --eval '%{fedora}')
rpm --import /etc/pki/rpm-gpg/RPM-GPG-KEY-fedora-$releasever-primary
rpm --import /etc/pki/rpm-gpg/RPM-GPG-KEY-gravity
if [[ "$kiwi_profiles" == *"Experimental"* ]]; then
    rpm --import /usr/share/gravity-image-builder/RPM-GPG-KEY-gravity-experimental
    touch /etc/gravity-experimental-image
fi
echo "Packages within this disk image"
rpm -qa --qf '%{size}\t%{name}-%{version}-%{release}.%{arch}\n' |sort -rn

# Note that running rpm recreates the rpm db files which aren't needed or wanted
rm -f /var/lib/rpm/__db*

#======================================
# Override `DEFAULTKERNEL` in /etc/sysconfig/kernel
# The file is now owned by grubby
#======================================
sed -i 's:\(DEFAULTKERNEL=\)kernel-core:\1kernel-16k-core:' /etc/sysconfig/kernel

#======================================
# Generate boot.bin
#======================================
# Fail closed if a stock package silently satisfied a Gravity dependency.
for package in kernel-16k-core mesa-dri-drivers mesa-vulkan-drivers gravity-bootloader uboot-images-armv8; do
    [[ "$(rpm -q --qf '%{RELEASE}' "$package")" == *gravity* ]]
done
if [[ "$kiwi_profiles" == *"Experimental"* ]]; then
    for package in gravity-bootloader uboot-images-armv8 beatdropd gravity-platform-metapackage-core; do
        [[ "$(rpm -q --qf '%{RELEASE}' "$package")" == *gravity.experimental* ]]
    done
fi
test -s /boot/dtb/apple/t8132-j773g.dtb

# Both M4 profiles use protected kernel audio, not the legacy userspace DSP.
if [[ "$kiwi_profiles" == *"WorkstationCommon"* ]]; then
    shopt -s nullglob
    audio_configs=(/boot/config-*16k*)
    (( ${#audio_configs[@]} > 0 ))
    for audio_config in "${audio_configs[@]}"; do
        if [[ "$kiwi_profiles" == *"Experimental"* ]]; then
            grep -qx 'CONFIG_SND_SOC_APPLE_SPEAKER_SAFETY=y' "$audio_config"
            grep -qx 'CONFIG_ARM_APPLE_M4_CPUIDLE=y' "$audio_config"
        else
            grep -qx 'CONFIG_SND_SOC_APPLE_T8132_SPEAKER=y' "$audio_config"
        fi
        grep -qx 'CONFIG_SND_SOC_TAS2764=y' "$audio_config"
        grep -qx 'CONFIG_SND_SOC_APPLE_MCA=y' "$audio_config"
    done
    shopt -u nullglob
    for forbidden in gravity-platform-metapackage gravity-platform-metapackage-audio asahi-audio speakersafetyd gravity-speakersafetyd; do
        if rpm -q "$forbidden"; then
            echo "Unexpected legacy audio dependency in M4 image: $forbidden" >&2
            exit 1
        fi
    done
    # Remove only the obsolete files created by earlier versions of this recipe.
    rm -f /etc/modprobe.d/gravity-test-no-internal-audio.conf
    rm -f /etc/dracut.conf.d/gravity-test-no-internal-audio.conf
    if [[ -L /etc/systemd/system/speakersafetyd.service ]] && \
       [[ $(readlink /etc/systemd/system/speakersafetyd.service) == /dev/null ]]; then
        rm /etc/systemd/system/speakersafetyd.service
    fi
    # Purge the old initramfs blacklist; this builder is not the target Mac.
    dracut --force --regenerate-all --no-hostonly
fi

if [[ "$kiwi_profiles" == *"Workstation-KDE-Test"* ]]; then
    touch /etc/gravity-hardware-test-image
    # Keep this explicitly non-release image on the same staging repository.
    sed -i 's|/fedora-\$releasever-\$basearch/|/fedora-$releasever-$basearch-devel/|' /etc/yum.repos.d/gravity.repo
fi
update-m1n1 /boot/efi/m1n1/boot.bin
test -s /boot/efi/m1n1/boot.bin
rm /boot/efi/.builder

exit 0
