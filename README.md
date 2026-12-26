# Video İndirici

Web sitelerindeki videoları kişisel kullanım için indirir: YouTube, X, Instagram, TikTok, Facebook, Dailymotion, Twitch ve [yt-dlp'nin tanıdığı](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md) yüzlerce site. Tanımadığı sitelerde de Chrome eklentisi sayfada oynayan videoyu bulur. 

**[İndir](../../releases/latest)**: `Video-Indirici.exe`. Kurulum yok, dosyayı açman yeterli. Windows ilk açılışta "bilinmeyen yayıncı" uyarısı gösterebilir, çünkü program dijital imzalı değil.

Dosyayı kalıcı bir klasöre koy: "Windows açılınca başlasın" seçeneği dosyanın durduğu yeri kaydeder.

## Kullanım

1. Linki kutuya yapıştır, kaliteyi ve klasörü seç, **İndir**'e bas.
2. Listede her indirmeyi durdurabilir, devam ettirebilir ya da iptal edebilirsin.
3. İnternet koparsa ya da program kapanırsa indirme kaldığı yerden sürer.
4. Pencereyi kapatınca program saatin yanında açık kalır. Tamamen kapatmak için simgeye sağ tıkla, **Çıkış**.

## Chrome eklentisini kurma

1. Video İndirici'yi aç, **Ayarlar**'a gir, **Eklenti Klasörünü Aç**'a bas. Açılan klasörün yerini gör (`%LOCALAPPDATA%\VideoIndirici\eklenti`).
2. Chrome'da adres çubuğuna `chrome://extensions` yaz, Enter'a bas.
3. Sağ üstteki **Geliştirici modu**nu aç (Almanca: *Entwicklermodus*).
4. Sol üstte çıkan **Paketlenmemiş öğe yükle**'ye bas (*Entpackte Erweiterung laden*) ve 1. adımdaki klasörü seç.
5. Eklentinin ayar sayfası kendiliğinden açılır. Programda **Ayarlar > Kodu Kopyala**'ya bas, kodu bu sayfaya yapıştır, **Kaydet ve Dene**'ye bas. "Bağlandı" yazmalı.
6. İstersen Chrome'daki yapboz simgesinden eklentiyi sabitle.

Artık her sitede, videonun üstüne gelince sağ üst köşesinde **İndir** düğmesi çıkar.
Eklenti simgesine basınca sayfada bulunan bütün videolar listelenir. Yanlış video inerse (örneğin reklam) doğrusunu bu listeden seç. Liste boşsa önce videoyu oynat.
Kurmadan önce açık olan sekmeleri bir kez yenile. Program kapalıysa eklenti bunu söyler.
Klasörü silme ya da taşıma, Chrome eklentiyi oradan çalıştırır.

## Bilmen gerekenler

- YouTube için bilgisayarda [Node.js](https://nodejs.org) kurulu olmalı. Yoksa bazı kaliteler çıkmayabilir.
- **Girişimi kullan** (eklenti ayarı, kapalı gelir): Instagram ve Reddit gibi siteler bazı videoları yalnızca giriş yapana verir. Açarsan, İndir'e bastığında o sitenin çerezleri bilgisayarındaki programa gider. Program çerezleri diske yazmaz, YouTube ve Google çerezleri hiç alınmaz.
- Eklenti, videoyu bulabilmek için açtığın sayfalardaki video adreslerine bakar. Bunlar tarayıcıda kalır, yalnızca İndir'e basınca bilgisayarındaki programa gider.
- Siteler sık değişir. Videolar inmemeye başlarsa **Ayarlar > Güncelle**.
- Kopya korumalı (Netflix, Disney+ gibi), ücretli ve gizli videolar ile canlı yayınlar inmez. Vimeo gibi bazı siteler programları engelleyebilir.
- Bir sayfada 10'dan fazla video varsa istediğin videoyu açıp onun linkini gönder.
- Telif hakkına ve sitelerin kurallarına uymak sana kalır.
- Adı geçen sitelerle bir bağlantısı yoktur.

## Kaynaktan derleme

Python 3.13 ile: `pip install "yt-dlp[default]" PySide6-Essentials pyinstaller imageio-ffmpeg`, sonra `build.ps1`.
Testler: `tests` klasöründe `python test_core.py`, `python test_rest.py`, `python test_window.py`, `node test_extension.mjs`.

## Lisans

Bu programın kendi kodu MIT lisanslıdır (`LICENSE`). `Video-Indirici.exe` ayrıca aşağıdaki yazılımları içerir. Lisans metinleri `licenses` klasöründe.

| Yazılım | Lisans | Kaynak kodu |
|---|---|---|
| FFmpeg 9.0.2 (ayrı bir program olarak çalışır) | GPL-3.0 | [ffmpeg.org](https://ffmpeg.org/releases/ffmpeg-9.0.2.tar.xz), derleme: [imageio-binaries](https://github.com/imageio/imageio-binaries), [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) |
| Qt ve PySide6-Essentials 6.12.1 | LGPL-3.0 | [Qt](https://download.qt.io/official_releases/qt/6.12/6.12.1/single/), [PySide6](https://download.qt.io/official_releases/QtForPython/pyside6/) |
| yt-dlp 2026.12.12, yt-dlp-ejs 0.9.0 | Unlicense | [yt-dlp](https://github.com/yt-dlp/yt-dlp), [ejs](https://github.com/yt-dlp/ejs) |
| Python 3.13 | PSF | [python.org](https://www.python.org/downloads/source/) |

Qt'yi kendi sürümünle değiştirmek istersen programı `build.ps1` ile kendi PySide6 kurulumundan yeniden derleyebilirsin.
