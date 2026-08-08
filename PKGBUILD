# Maintainer: Your Name <you@example.com>
pkgname=niribinds-git
_pyname=niribinds
pkgver=1.0.0
pkgrel=1
pkgdesc="Search Niri Keybinds in TUI browser and launcher"
arch=('any')
url="https://github.com/thederpykrafter/niribinds"
license=('MIT')
depends=('python' 'niri')
makedepends=('git')
source=("git+${url}.git")
sha256sums=('SKIP')

package() {
    install -Dm755 "${srcdir}/${pkgname}/${pkgname}" "${pkgdir}/usr/bin/${pkgname}"

    install -Dm644 "${srcdir}/${pkgname}/LICENSE" "${pkgdir}/usr/share/licenses/${pkgname}/LICENSE"
}
