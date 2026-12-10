include $(TOPDIR)/rules.mk

PKG_NAME:=luci-app-zju-connect
PKG_VERSION:=0.1.1
PKG_RELEASE:=1
PKG_LICENSE:=MIT
PKG_MAINTAINER:=Kenvix

LUCI_TITLE:=LuCI support for ZJU Connect
LUCI_DEPENDS:=+luci-base +rpcd +python3 +ip-full +nftables +kmod-tun +firewall4 +conntrack
LUCI_PKGARCH:=all

define Package/$(PKG_NAME)/conffiles
/etc/config/zju-connect
endef

include $(TOPDIR)/feeds/luci/luci.mk

# call BuildPackage - OpenWrt buildroot signature
