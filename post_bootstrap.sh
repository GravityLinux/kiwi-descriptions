#!/bin/bash

# Flag file to ensure update-graviton doesn't try to autodetect the ESP
mkdir -p /boot/efi/graviton
touch /boot/efi/.builder

exit 0
