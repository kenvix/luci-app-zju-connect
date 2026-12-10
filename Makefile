include $(TOPDIR)/rules.mk

PKG_NAME:=luci-app-zju-connect
PKG_VERSION:=0.1.2
PKG_RELEASE:=2
PKG_LICENSE:=MIT
PKG_MAINTAINER:=Kenvix

LUCI_TITLE:=LuCI support for ZJU Connect
LUCI_DEPENDS:=+luci-base +rpcd +python3 +ip-full +nftables +kmod-tun +firewall4 +conntrack
LUCI_PKGARCH:=all

define Package/$(PKG_NAME)/conffiles
/etc/config/zju-connect
endef

define Build/Prepare/luci-app-zju-connect
	chmod 0600 $(PKG_BUILD_DIR)/root/etc/config/zju-connect
endef

define Package/$(PKG_NAME)/postinst
$(file <$(CURDIR)/packaging/postinst)
endef

define Package/$(PKG_NAME)/prerm
$(file <$(CURDIR)/packaging/prerm)
endef

include $(TOPDIR)/feeds/luci/luci.mk

# call BuildPackage - OpenWrt buildroot signature
