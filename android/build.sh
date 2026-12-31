#!/bin/bash
# Builds dist/ScanToText-<version>-android-arm64.apk
# Needs: ANDROID_HOME with platform 36, build-tools 36, NDK 28.2.13676358 and CMake 3.31.6; JDK 17-21; Gradle 9; Python 3.13; curl
# Signing: STT_KEYSTORE (alias scantotext) and STT_KEYPASS. Keep that key: updates must carry the same one.
set -e
cd "$(dirname "$0")"; D=$PWD; V=$(sed -n "s/^__version__ = '\(.*\)'/\1/p" ../scantotext/__init__.py); W=${BUILD_DIR:-$D/build}; ABIS=${STT_ABIS:-arm64-v8a}; mkdir -p "$W" ../dist app/jni app/tess/tessdata app/py
N=$ANDROID_HOME/ndk/28.2.13676358; K=$ANDROID_HOME/cmake/3.31.6/bin; STRIP=$N/toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-strip
get(){ [ -s "$W/$3" ] || { curl -fsSL -o "$W/$3.part" "$1"; mv "$W/$3.part" "$W/$3"; }; echo "$2  $W/$3" | sha256sum -c --quiet; }
get https://github.com/DanBloomberg/leptonica/releases/download/1.87.0/leptonica-1.87.0.tar.gz c73363397f96eb1295602bf44d708a994ad42046c791bf03ea0505d829bdb6a7 lept.tgz
get https://github.com/tesseract-ocr/tesseract/archive/refs/tags/5.5.6.tar.gz 0344a7f4dee60cb59aa3898537db71e704657e7ed5d1ab3d4abf21f15c8a6cdd tess.tgz
get https://github.com/ggml-org/llama.cpp/releases/download/b13813/llama-b13813-bin-android-arm64.tar.gz e4da224c01f27db5f77aa15a60112e0821c5143a171240acce65b2ccb638cec6 llama.tgz
[ -d "$W/leptonica-1.87.0" ] || tar xzf "$W/lept.tgz" -C "$W"
if [ ! -d "$W/tesseract-5.5.6" ]; then tar xzf "$W/tess.tgz" -C "$W"
  python3 - "$W/tesseract-5.5.6/CMakeLists.txt" <<'P'
import re,sys
p=sys.argv[1]; s=open(p).read(); s=re.sub(r'  find_package\(CpuFeaturesNdkCompat REQUIRED\)\n','',s); s=re.sub(r'  target_include_directories\(\s*libtesseract\s*PRIVATE "\$\{CpuFeaturesNdkCompat_DIR\}[^)]*\)\n','',s); s=s.replace('  target_link_libraries(libtesseract PRIVATE CpuFeatures::ndk_compat)\n',''); open(p,'w').write(s)
P
fi
get https://codeload.github.com/harfbuzz/harfbuzz/tar.gz/refs/tags/10.4.0 0d25a3f74af4e8744700ac19050af5a80ae330378a5802a5cd71e523bb6fda1f hb.tgz
[ -d "$W/harfbuzz-10.4.0" ] || tar xzf "$W/hb.tgz" -C "$W"
for A in ${ABIS//,/ }; do
  mkdir -p app/jni/$A
  if [ ! -s app/jni/$A/libstthb.so ]; then
    case $A in
      arm64-v8a) triplet=aarch64-linux-android ;;
      x86_64) triplet=x86_64-linux-android ;;
      armeabi-v7a) triplet=armv7a-linux-androideabi ;;
      x86) triplet=i686-linux-android ;;
      *) exit 1 ;;
    esac
    "$N/toolchains/llvm/prebuilt/linux-x86_64/bin/${triplet}26-clang++" -std=c++17 -Os -shared -fPIC -static-libstdc++ \
      -DNDEBUG -ffile-prefix-map="$W"=. -Wl,-z,max-page-size=16384 -Wl,-soname,libstthb.so \
      "$W/harfbuzz-10.4.0/src/harfbuzz.cc" -o "$W/hb-$A.so"
    "$STRIP" -o app/jni/$A/libstthb.so "$W/hb-$A.so"
  fi
  if [ ! -s app/jni/$A/libtesseractcli.so ]; then
    P=$W/out-$A; C="-G Ninja -DCMAKE_MAKE_PROGRAM=$K/ninja -DCMAKE_TOOLCHAIN_FILE=$N/build/cmake/android.toolchain.cmake -DANDROID_ABI=$A -DANDROID_PLATFORM=android-26 -DANDROID_STL=c++_static -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DCMAKE_INSTALL_PREFIX=$P -DCMAKE_FIND_ROOT_PATH=$P"
    C="$C -DCMAKE_C_FLAGS=-ffile-prefix-map=$W=. -DCMAKE_CXX_FLAGS=-ffile-prefix-map=$W=."  # keeps the folder names of this computer out of the program
    "$K/cmake" -S "$W/leptonica-1.87.0" -B "$W/lept-$A" $C -DBUILD_PROG=OFF -DENABLE_ZLIB=OFF -DENABLE_PNG=OFF -DENABLE_GIF=OFF -DENABLE_JPEG=OFF -DENABLE_TIFF=OFF -DENABLE_WEBP=OFF -DENABLE_OPENJPEG=OFF; "$K/ninja" -C "$W/lept-$A" install
    "$K/cmake" -S "$W/tesseract-5.5.6" -B "$W/tess-$A" $C -DCMAKE_INSTALL_PREFIX=/usr -DBUILD_TRAINING_TOOLS=OFF -DDISABLE_CURL=ON -DDISABLE_ARCHIVE=ON -DDISABLE_TIFF=ON -DLEPT_TIFF_RESULT=1 -DLEPT_TIFF_RESULT__TRYRUN_OUTPUT= -DOPENMP_BUILD=OFF -DLeptonica_DIR="$P/lib/cmake/leptonica"; "$K/ninja" -C "$W/tess-$A" tesseract
    "$STRIP" -o app/jni/$A/libtesseractcli.so "$(find "$W/tess-$A" -name tesseract -type f -perm -u+x | head -1)"
  fi
  if [ $A = arm64-v8a ] && [ ! -s app/jni/$A/libllamaserver.so ]; then
    rm -rf "$W/ll"; mkdir "$W/ll"; tar xzf "$W/llama.tgz" -C "$W/ll"; for f in "$W"/ll/*/lib{ggml,ggml-base,ggml-cpu-*,llama,llama-common,llama-server-impl,mtmd}.so; do "$STRIP" -o app/jni/$A/$(basename "$f") "$f"; done; "$STRIP" -o app/jni/$A/libllamaserver.so "$W"/ll/*/llama-server
  fi
done
while read -r H F; do [ -s app/tess/tessdata/$F ] || curl -fsSL -o app/tess/tessdata/$F https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/4.1.0/$F; done < ../packaging/tessdata.sha256
(cd app/tess/tessdata; sha256sum -c --quiet ../../../../packaging/tessdata.sha256)
rm -rf app/py/scantotext; cp -r ../scantotext app/py/; rm -rf app/py/scantotext/{gui.py,__pycache__,engine/__pycache__}
mkdir -p app/tess/licenses; cp ../LICENSE ../licenses/* app/tess/licenses/
"${GRADLE:-gradle}" --no-daemon -q assembleRelease
cp app/build/outputs/apk/release/app-release.apk ../dist/ScanToText-$V-android-${STT_NAME:-arm64}.apk; echo "Built dist/ScanToText-$V-android-${STT_NAME:-arm64}.apk"
