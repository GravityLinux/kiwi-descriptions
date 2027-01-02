"""Fast structural checks; KIWI in Fedora is the schema/solver authority."""
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]


class RecipeTests(unittest.TestCase):
    def test_m4_boot_arguments(self):
        tree = ET.parse(ROOT / 'platforms/workstation.xml').getroot()
        image_type = tree.find("preferences[@profiles='WorkstationCommon']/type")
        args = image_type.attrib['kernelcmdline'].split()
        self.assertNotIn('nohlt', args)
        self.assertNotIn('rhgb', args)
        self.assertNotIn('quiet', args)
        for arg in ('idle=nop', 'arm64.nowfxt', 'appledrm.hdmi_audio=1'):
            self.assertEqual(args.count(arg), 1, arg)
        for name in ('Workstation-KDE', 'Workstation-GNOME', 'Workstation-Sway',
                     'Workstation-KDE-Test', 'Workstation-KDE-Experimental',
                     'Workstation-GNOME-Experimental', 'Workstation-Sway-Experimental'):
            profile = tree.find(f"profiles/profile[@name='{name}']")
            self.assertIsNotNone(profile.find("requires[@profile='WorkstationCommon']"))

    def test_gnome_profile_closure(self):
        trees = [ET.parse(path).getroot() for folder in ('components', 'platforms', 'repositories')
                 for path in (ROOT / folder).glob('*.xml')]
        profiles = {p.attrib['name']: p for tree in trees for p in tree.findall('profiles/profile')}
        def closure(name):
            result = {name}
            for requirement in profiles[name].findall('requires'):
                result |= closure(requirement.attrib['profile'])
            return result
        gnome = closure('Workstation-GNOME')
        gnome_exp = closure('Workstation-GNOME-Experimental')
        self.assertTrue({'Stable', 'WorkstationCommon',
                         'DesktopCommon', 'GNOME-Desktop'} <= gnome)
        self.assertNotIn('Experimental', gnome)
        self.assertNotIn('KDE-Desktop', gnome)
        self.assertNotIn('Sway-Desktop', gnome)
        self.assertTrue({'Stable', 'Experimental', 'WorkstationCommon',
                         'DesktopCommon', 'GNOME-Desktop'} <= gnome_exp)
        def items(selected, kind):
            return {p.attrib['name'] for tree in trees for group in tree.findall('packages')
                    if group.attrib.get('profiles') in selected for p in group.findall(kind)}
        pkgs = items(gnome, 'package')
        exp_pkgs = items(gnome_exp, 'package')
        ignores = items(gnome, 'ignore')
        collections = items(gnome, 'namedCollection')
        self.assertIn('workstation-product-environment', collections)
        self.assertTrue({'gravity-release', 'gravity-release-identity-basic',
                         'beatdropd', 'gravity-audio'} <= pkgs)
        self.assertNotIn('gravity-repos-experimental', pkgs)
        self.assertIn('gravity-repos-experimental', exp_pkgs)
        self.assertNotIn('gravity-platform-metapackage-plasma', pkgs)
        self.assertTrue({'fedora-release-workstation',
                         'fedora-release-identity-workstation'} <= ignores)

    def test_stable_and_experimental_profiles_are_separate(self):
        trees = [ET.parse(path).getroot() for folder in ('components', 'platforms', 'repositories')
                 for path in (ROOT / folder).glob('*.xml')]
        profiles = {p.attrib['name']: p for tree in trees for p in tree.findall('profiles/profile')}
        def closure(name):
            result = {name}
            for requirement in profiles[name].findall('requires'):
                result |= closure(requirement.attrib['profile'])
            return result
        sway = closure('Workstation-Sway')
        sway_exp = closure('Workstation-Sway-Experimental')
        kde = closure('Workstation-KDE')
        kde_exp = closure('Workstation-KDE-Experimental')
        self.assertTrue({'Stable', 'Sway-Desktop'} <= sway)
        self.assertNotIn('Experimental', sway)
        self.assertNotIn('KDE-Desktop', sway)
        self.assertTrue({'Stable', 'Experimental', 'Sway-Desktop'} <= sway_exp)
        self.assertNotIn('KDE-Desktop', sway_exp)
        self.assertNotIn('Experimental', kde)
        self.assertTrue({'Stable', 'Experimental', 'KDE-Desktop'} <= kde_exp)
        self.assertNotIn('Sway-Desktop', kde_exp)
        def packages(selected):
            return {p.attrib['name'] for tree in trees for group in tree.findall('packages')
                    if group.attrib.get('profiles') in selected for p in group.findall('package')}
        self.assertTrue({'sway', 'sway-config-fedora', 'sddm-wayland-sway',
                         'initial-setup-gui-wayland-sway', 'beatdropd', 'gravity-audio'} <= packages(sway))
        self.assertNotIn('gravity-repos-experimental', packages(sway))
        self.assertIn('gravity-repos-experimental', packages(sway_exp))
        self.assertNotIn('gravity-platform-metapackage-plasma', packages(sway))
        self.assertIn('gravity-platform-metapackage-plasma', packages(kde))
        self.assertTrue({'beatdropd', 'gravity-audio'} <= packages(kde))
        repos = {repo.attrib['alias']: repo for tree in trees for repo in tree.findall('repository')}
        self.assertEqual(repos['gravity'].attrib['priority'], repos['gravity-experimental'].attrib['priority'])

    def test_no_obsolete_publishers_or_repository_endpoints(self):
        for name in ('builder.py', 'make-asahi-installer-package.sh', 'repositories/asahi.xml', '.zuul.yaml'):
            self.assertFalse((ROOT / name).exists(), name)
        for directory in ('repositories', 'components', 'platforms'):
            for path in (ROOT / directory).glob('*.xml'):
                contents = path.read_text()
                self.assertNotIn('results/@asahi/', contents)
                self.assertNotIn('fedora-asahi-remix.org', contents)
                self.assertNotIn('Fedora-Asahi-Remix', contents)
        config = ET.parse(ROOT / 'config.xml').getroot()
        self.assertEqual(config.attrib['name'], 'Gravity-Linux')
        self.assertEqual(config.attrib['displayname'], 'Gravity Linux')
        for path in ROOT.rglob('*'):
            if path.is_file() and '.git' not in path.parts and path.suffix in ('.pem', '.key'):
                self.fail(f'Unexpected key material: {path}')

    def test_active_includes_and_repositories(self):
        def load(path):
            tree = ET.parse(path).getroot()
            yield tree
            for include in tree.findall('include'):
                yield from load(ROOT / include.attrib['from'].removeprefix('this://./'))
        trees = list(load(ROOT / 'config.xml'))
        self.assertEqual(trees[0].findtext('preferences/release-version'), '44')
        self.assertEqual(trees[0].findtext('preferences/rpm-check-signatures'), 'true')
        for tree in trees:
            for repo in tree.findall('repository'):
                url = repo.find('source').attrib['path']
                self.assertNotIn('@asahi', url)
                self.assertNotIn('$', url)
                self.assertIsNotNone(repo.find('source/signing'))

    def test_audio_profiles_use_kernel_protection(self):
        tree = ET.parse(ROOT / 'platforms/workstation.xml').getroot()
        def names(profile, kind):
            return {e.attrib['name'] for p in tree.findall('packages')
                    if p.attrib.get('profiles') == profile for e in p.findall(kind)}
        common = names('WorkstationCommon', 'package')
        self.assertNotIn('gravity-platform-metapackage', common)
        self.assertIn('gravity-platform-metapackage-core', common)
        for package in ('pipewire', 'pipewire-alsa', 'pipewire-pulseaudio', 'wireplumber',
                        'beatdropd', 'gravity-audio'):
            self.assertIn(package, common)
        for package in ('speakersafetyd', 'gravity-speakersafetyd', 'asahi-audio'):
            self.assertIn(package, names('WorkstationCommon', 'ignore'))
        config = (ROOT / 'config.sh').read_text()
        self.assertNotIn('systemctl mask speakersafetyd.service', config)
        self.assertIn('CONFIG_SND_SOC_APPLE_SPEAKER_SAFETY=y', config)
        self.assertIn('CONFIG_ARM_APPLE_M4_CPUIDLE=y', config)
        self.assertIn('CONFIG_SND_SOC_TAS2764=y', config)
        self.assertIn('CONFIG_SND_SOC_APPLE_MCA=y', config)
        self.assertIn('rm -f /etc/modprobe.d/gravity-test-no-internal-audio.conf', config)
        self.assertFalse((ROOT / 'root/usr/share/gravity-image-test/no-internal-audio.conf').exists())
        self.assertIn('dracut --force --regenerate-all --no-hostonly', config)
        self.assertIn('t8132-j773g.dtb', config)
        self.assertIn('initial-setup.service.d/10-gravity-vt7.conf', config)
        self.assertIn('ExecStartPre=/usr/bin/chvt 7', config)
        self.assertIn('systemctl enable chronyd.service', config)


if __name__ == '__main__':
    unittest.main()
