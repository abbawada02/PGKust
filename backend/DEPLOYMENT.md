# Backend deployment notes

## WeasyPrint 68.1 system dependencies

The backend pins `weasyprint==68.1` in `requirements.txt`. Installing the Python
package alone is not sufficient: WeasyPrint also needs native text-rendering
libraries, including Pango 1.44 or later.

The production OS has not been selected for this project. The following
platform-specific package sets are references from the
[WeasyPrint 68.1 installation guide](https://doc.courtbouillon.org/weasyprint/v68.1/first_steps.html#installation),
not a declaration that any one platform is the production target. Select and
verify the matching installation instructions after the production OS is
decided; do not install every list.

### Debian 11 or later

For a Python virtual environment using available wheels:

```sh
apt install python3-pip libpango-1.0-0 libpangoft2-1.0-0
```

When wheels are unavailable and Python packages must be built, the upstream
guide additionally lists `libjpeg-dev`, `libopenjp2-7-dev`, and `libffi-dev`.

### Ubuntu 20.04 or later

For a Python virtual environment using available wheels:

```sh
apt install python3-pip libpango-1.0-0 libharfbuzz0b libpangoft2-1.0-0
```

When wheels are unavailable and Python packages must be built, the upstream
guide additionally lists `libffi-dev`, `libjpeg-dev`, and `libopenjp2-7-dev`.

### Alpine Linux 3.12 or later

The upstream virtual-environment package list is:

```sh
apk add py3-pip gcc musl-dev python3-dev pango zlib-dev jpeg-dev openjpeg-dev g++ libffi-dev
```

### Arch Linux

For a Python virtual environment using available wheels:

```sh
pacman -S python-pip pango
```

When wheels are unavailable, the upstream guide additionally lists `gcc`,
`libjpeg-turbo`, and `openjpeg2`.

### Fedora 34 or later

For a Python virtual environment using available wheels:

```sh
yum install python-pip pango
```

When wheels are unavailable, the upstream guide additionally lists
`gcc`, `python3-devel`, `gcc-c++`, `zlib-devel`, `libjpeg-devel`,
`openjpeg2-devel`, and `libffi-devel`.

### Windows

The upstream guide supports Windows 11 64-bit and requires the GTK3 runtime.
Install the latest
[GTK3 runtime for Windows](https://github.com/tschoonj/GTK-for-Windows-Runtime-Environment-Installer/releases)
and ensure its DLL directory is available to the backend process. The local
development environment currently reports a missing `libgobject-2.0-0` shared
library; this is a native-library loading error, not a missing Python package.

### macOS

The upstream guide documents Homebrew installation with `brew install weasyprint`.
For deployments that use the project's pinned pip requirements, confirm the
native libraries required by that environment against the upstream guide.

Run `weasyprint --info` in the selected production environment to verify the
installation. The final package installation instructions must be selected
once the production OS and release are decided.
