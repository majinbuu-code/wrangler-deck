#!/bin/zsh
# 编译 Wrangler Deck.app。用法：mac/build.sh 输出文件夹
set -eu
root=${0:A:h:h}; out=${1:?请指定输出文件夹}; app="$out/Wrangler Deck.app"; tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
[[ -e "$app" ]] && { print "已经存在：$app"; exit 1 }
c="$app/Contents"; mkdir -p "$c/MacOS" "$c/Resources/toolbox"
for f in "$root"/*.py; do [[ ${f:t} == test_* ]] || cp "$f" "$c/Resources/toolbox/"; done
cp -R "$root/web" "$c/Resources/toolbox/web"
swiftc -O -swift-version 5 -parse-as-library -target "$(uname -m)-apple-macosx14.0" "$root/mac/AIToolbox.swift" -o "$c/MacOS/AIToolbox"
/usr/bin/swift "$root/mac/icon.swift" "$root/mac/icon.png" "$root/mac/icon-small.png" "$tmp/icon.iconset"
iconutil -c icns "$tmp/icon.iconset" -o "$c/Resources/icon.icns"
cat > "$c/Info.plist" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>local.ai-toolbox</string><key>CFBundleName</key><string>Wrangler Deck</string>
<key>CFBundleExecutable</key><string>AIToolbox</string><key>CFBundleIconFile</key><string>icon</string>
<key>CFBundlePackageType</key><string>APPL</string><key>CFBundleShortVersionString</key><string>1.0</string>
<key>CFBundleVersion</key><string>$(date +%Y%m%d%H%M)</string><key>LSMinimumSystemVersion</key><string>14.0</string>
<key>LSUIElement</key><true/><key>CFBundleDevelopmentRegion</key><string>zh_CN</string>
<key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
P
codesign --force --sign - "$app"; codesign --verify --strict "$app"
print "已生成：$app"
