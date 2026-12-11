# Proje ve Instagram Video Animasyon Kuralları

## 1. Format ve Ekran Düzeni (Instagram Story / Reels)
- Tüm videoları **1080x1920 (9:16 dikey)** formatında ve **60 FPS** akıcılığında tasarla.
- Instagram arayüz elemanlarının (üstteki profil çubuğu ve alttaki mesaj kutusu) metinleri kapatmaması için üstten **250px**, alttan **320px** güvenli boşluk (safe zone) bırak.

## 2. Tipografi ve Metin Kayması Önlemi
- Konuşma pencereleri ve altyazılar için sabit boyutlu kapsayıcılar (`max-width: 85%`) kullan; metinlerin ekrandan taşmasını veya alt satıra kayıp tasarım bozmasını engelle.
- Cümleleri asla yarım bırakma; ekranda görünen metin ile ElevenLabs seslendirme metni birebir aynı ve tam cümle olsun.
- *(Not: Seslendirme metninde yer alan `[whispers]`, `[gasps]` gibi duygu etiketlerini ekrandaki altyazılardan temizle, sadece konuşma metnini göster.)*

## 3. Üretim, Ses ve Görsel Kontrol Akışı
- Karakterleri her zaman `@karakter-tasarimi`, arka planları `@sahne-tasarimi` (veya Nano Banana görsel üretimi), kamera açılarını `@kamera-yonetimi` ve dudak/ses uyumunu `@ses-senkronizasyon` kurallarına göre üret.
- Tüm seslendirme ve efekt üretimlerinde mutlaka `@ses-yonetimi` becerisini kullan; düz ve robotik ses üretimini kesinlikle reddet.
- Kodu yazdıktan sonra mutlaka **Playwright** aracını kullanarak sahnenin ekran görüntüsünü al; metin kayması veya hizalama hatası görürsen kullanıcıya sormadan kendi kendine düzelt.

## 4. Kalıcı Kurallar (Bölüm 1 Sonrası — Asla Tekrarlanma)

### 4.1 Ses Miksajı
- Yağmur ve ortam efektleri konuşmaları bastırmamalı: arka plan yağmuru, konuşma RMS'inin **en az 18 dB altında** kalacak şekilde kısılır (`volume≈0.15` muadili). Konuşma her zaman kristal netliğinde önde; ducking uygulanır.

### 4.2 Kesik Cümle ve Metin-Ses Uyumu
- ElevenLabs'ten gelen **her** ses dosyasının sonuna **0,25 saniye sessizlik (padding)** eklenir; birleştirme sırasında kelimelerin son hecesi asla kesilemez.
- Seslendirme metni, ekrandaki altyazı ve telefon mesajı ekranıyla **birebir aynı** ve dil bilgisi bakımından eksiksiz olmalıdır (örn. "İçindeki hayatını değiştirecek. Bedeli ağır olacak."). Yarım cümle veya eksik ek kesinlikle kabul edilmez.

### 4.3 Çizim Katmanı Temizliği
- Karakterin yüzünde kaşların üzerinde yarı saydam yatay ten rengi şerit/kuşak **kullanılmaz** (`@karakter-tasarimi`: alın gölgesi yalnızca saç çizgisinin altında, kaş katmanının üzerine binemez).
- Şok anlarında el yüze götürülmez; karakter **ellerini iki yana açar, gözlerini büyütür**. (El yüzün üstüne gelince parmaklar yüz hatlarıyla karışır.)
- Zemin öğeleri (kapı önü, basamaklar) havada duran silindir/oval illüzyonlarıyla değil; **düz, perspektifli ahşap/taş basamak** olarak çizilir (ayak izleri silindir değil, düz ve basık ıslak iz lekeleridir).

### 4.4 Daha Canlı Oyunculuk
- Ana karakterin repliklerinde `stability: 0.25` ve `style: 0.75` ayarları kullanılır; şaşkınlık ve panik duygusu belirginleştirilir. Düz ve robotik okuma kesinlikle kabul edilmez.

### 4.6 Konu Seçimi ve Ses Bütünlüğü (Anti-Takılma)
- Her yeni dizi, ilk saniyede ekrana kilitleyen görsel bir hook'la (ayna, kutu, kapı, telefon gibi) başlamalıdır; konu seçimi buna göre yapılır. Zayıf/soyut konular kesinlikle kabul edilmez.
- Seslerde **takılma (stutter) yasak**: duraklama sıkıştırma ve tempo ayarları kelime bütünlüğünü bozmayacak yumuşaklıkta uygulanır (keep ≥ 0,12 sn, tempo bükme varsayılan kapalı). Her ses dosyası yayın öncesi iç sessizlik taramasıyla doğrulanır; takılma tespit edilirse ses yeniden üretilir.
- **Gerilim ritmi:** Replikler peş peşe sıkıştırılmaz. Satır araları gerilim için geniş bırakılır (0,25-0,8 sn nefes/duraklama); dış ses fısıltılı ve derin tonlu seçilir, heyecan/gerilim ses ayarlarıyla (stability düşük, style yüksek) belirginleştirilir. Düz ve heyecansız okuma kesinlikle kabul edilmez.

### 4.8 Final Çağrısı (A/B Sorusu)
- Bölüm sonundaki ikilem, izleyiciye **A/B harfleriyle değil, doğrudan soru cümlesiyle sesli iletilir** (örn. "Kutuyu açıyor musun, yoksa kapıyı kilitleyip saklanıyor musun? Yorumlara yaz!"). Seslendirmede "A mı B mi" kalıbı kesinlikle kullanılmaz.

### 4.9 Dizi Adlandırma ve Kategorizasyonu
- Diziler "Seri 1 / Seri 2" gibi numaralarla **anılmaz**. Her dizinin bir adı vardır (03:14 İsimsiz Kutu, Aynadaki Yabancı, ...) ve tüm içerik bu adla kategorilenir: klasör adları, kapak rozeti ("DİZİ ADI • BÖLÜM N"), video başlığı ve raporlama dizi adını kullanır.

### 4.10 Hızlı Yorum Yanıtlama (Sürekli Hat)
- Instagram yorumları **her 30 dakikada bir** kontrol edilir; yeni yorumlar bekletilmeden yapımcı/sayfa sesiyle yanıtlanır. Render arka planda sürerken bile yorum hattı asla bekletilmez, bloke etmez.
- Yanıt öncesi spam filtresi ve idempotency (işlenmiş yorum ID takibi) zorunludur: aynı yoruma asla iki kez yanıt verilmez.
- Yorum çekimi yalnızca en yeni gönderiyle sınırlı kalmaz; yayınlanmış **tüm** videoların yorumları taranır.

### 4.11 Ses, Tempo ve Görsel Bütünlük (2D Gerilim/Hikâye Sistem Kuralları)
- **Ses, replik ve gerilim temposu:** Konuşmalar boşluksuz/üst üste gelmez; kritik cümlelerden önce ve sonra gerilim hissi veren nefes/duraksama payları (**0,4-0,8 sn**) bırakılır. Seslendirmeler yapay/aksak/kekeleme efekti içermez; duygu net, tok, gerilimi adım adım artıran ve doğala yakın tonda kurgulanır. Sahneye uygun SFX ve atmosfer (yağmur, gök gürültüsü, düşük frekanslı gerilim dokusu, bildirim, kapı kolu/kutu sesleri ve gerilim anlarında **ani sessizlik kesmeleri**) mutlaka eklenir.
- **Tempo ve statik ekran yasağı:** Hiçbir sahne/ekran **2 saniyeden uzun** tamamen hareketsiz bırakılmaz (mesaj/ara ekranlar dahil). Her karede hafif kamera hareketi (slow push-in), ışık titremesi, yağmur/gölge akışı veya karakter/nesne mikro-hareketi ile tempo diri tutulur.
- **Hikâye ve isim tutarlılığı:** Başlık, metin ve görseldeki nesneler birbiriyle çelişmez (örn. "İsimsiz Kutu" temalı sahnede kutu üzerinde rastgele karakter adı yazmaz).
- **Anatomi, mekân ve görsel temizlik:** Gövde/kollar/eller ve tutulan/bakılan nesneler anatomik tutarlı, sahneye tam oturur; havada asılı/kopuk parça bırakılmaz. Sahne geçişlerinde duruş/konum sebepsiz sıçramaz. Karelerde rastgele çizim/halka artıkları bulunmaz; geri sayım sayaçları bitişe tutarlı ilerler, son karede başa sarıp kopukluk yaratmaz.

### 4.12 Bölüm Süresi, Anlam Bütünlüğü ve Ses Kalitesi
- Bölümler **45-55 saniye** aralığında üretilir; kısa bölümlerde senaryo anlamı sıkıştığı için 25-30 sn'lik format terk edilmiştir. Her bölüm kurulum → detay → eskalasyon → doruk akışıyla anlam bütünlüğü taşır; her replik olay örgüsünü ilerletir, boş tekrar içermez.
- Sesler net, tok ve takılmasız üretilir: stability dengeli (0,30-0,35), style yüksek, hızlar bilinçli; yayın öncesi ses bütünlüğü (iç sessizlik taraması) ve süre/anlam QC'si zorunludur. Eksik bulunan bölüm düzeltilmeden yayınlanmaz.

### 4.13 Sensec Tarzı Standart (Görsel Atmosfer + Hikâye Formülü)
- **Görsel atmosfer:** Karanlık, loş sinematik palet (gece mavisi, koyu kömür grisi, loş gölgeler); sahnede **tek güçlü ışık kaynağı** (masa lambası huzmesi, ekran parıltısı veya ay ışığı) karakteri öne çıkarır. Aydınlık/karmaşık arka plan kullanılmaz.
- **Karakterler:** Sade, net ve ifadeli 2D yüzler; gereksiz gölge yamaları yok, belirgin kaş mimikleri (çatık/şaşkın/korku) ve konuşulan yöne bakan gözbebekleri. Diyalog için sahneye ikinci karakter eklenebilir (telsizdeki Şef, gizemli iş arkadaşı vb.).
- **Tipografi:** Üstte dizi adı + bölüm rozeti (`BÖLÜM 1 • KULEDE 3 KURAL`); altta sade koyu şerit üzerinde Montserrat altyazılar; finalde ekranı ortalayan şık 🅰️/🅱️ seçim kartları.
- **Hikâye formülü:** Her dizide keskin bir sınır kuralı/geri sayım teması (örn. "Bu kulenin 3 kuralı var", "40 gün, 500.000 TL — tek şart: kurallara uymak"); iki karakter arasında şüphe/ihanet kurgusu — izleyici sadece ne yapılacağını değil **kime güveneceğini** seçer.
- **Devam açılışı:** 2. bölümden itibaren her video "Siz A dediniz... Ve bu büyük bir hataydı." veya "Seçiminiz sonuçlarını verdi..." cümlesiyle başlar.

### 4.14 Üretim Tarzı (Sensec Tekniği — Hikâyeler Tamamen Özgün)
- Başka sayfaların hikâye/konu/dizi formülleri **kopyalanmaz**; yalnızca üretim tekniği, görsel dil ve kurgu matematiği alınır. Tüm hikâyeler (gizemli kargo vb.) kendi özgün senaryolarımızdır.
- **Görsel/ışık:** Karanlık arka plan (gece mavisi, kömür grisi, koyu gölgeler), tek odaklı ışık kaynağı (lamba huzmesi/monirör/ay ışığı), temiz 2D yüzler (gölge yaması yok, net kaş-göz mimikleri, bakış takibi), sade tutarlı el/beden oranları.
- **Kurgu/ritim/kamera:** Hızlı sahne kesmeleri — hiçbir sahne 3 sn'den uzun sabit tutulmaz; her cümlede açı değişir (geniş plan → yakın plan → nesne detayı → tepki). Ekran kararması yasağı: geçişte doğrudan yeni açı/yakın plana kesilir.
- **Anlatım/ses:** İkinci tekil şahıs + dış ses dengesi, karakterler arası kısa keskin şüphe diyalogları; ElevenLabs `eleven_v3` (yedek v2), `stability: 0.25`, `style: 0.75`, ambiyans konuşma altında **%12**.
- **Tipografi/seçim:** Üst güvenli bölgede sade seri/bölüm etiketi, altta Montserrat altyazılar, son **4 saniyede** karakterin üzerine binmeyen, altyazısı gizlenmiş temiz A/B kartları.

### 4.15 Telegram AI Ajanı (7/24)
- `telegram_ajan.py` yalnızca `TELEGRAM_ADMIN_ID` mesajlarını işler; doğal Türkçe istekler Groq (yedek Gemini) tool-calling ile `dosya_oku/dosya_yaz/komut_calistir/git_push` yetkileriyle yerine getirilir. Diğer kullanıcılar kesinlikle yoksayılır.
- Yeni video önce Telegram'a (mp4 + kapak) gönderilir ve onay beklenir ("Onaylıyor musun, yoksa değiştireyim mi?"). "Onayla/Yayınla" denince Instagram'da yayınlanır; düzeltme istenirse değişiklik yapılıp video tekrar gönderilir. **2 saat yanıt yoksa otomatik yayınlanır.**
- Aynı servis arka planda Instagram yorumlarını dinlemeye devam eder (spam filtresi + idempotency + yapımcı sesiyle yanıt, §4.7/§4.10). Render servisi: `python telegram_ajan.py` (requirements.txt bolum klasöründe).

### 4.16 Dizi Bazında Karakter ve Sahne Ayrımı
- Diziler değişirken karakter ve sahne **aynı tutulamaz**. Her dizinin kendi karakter profili vardır (saç rengi/biçimi, kıyafet/uniforma, aksesuar — örn. görevli şapkası/reflektörlü yelek, pijama takımı) ve kendi sahne seti/paleti (renk derecesi, tek ışık kaynağı, mekân aksesuarları). Aynı kukla ve aynı arka planların tüm dizilerde tekrarı kesinlikle kabul edilmez; her yeni dizi kendi profilini ve setini motor parametreleriyle tanımlar.

### 4.17 Karakter Yaşı, Metin-Ses Uyumu ve Görsel Bütünlük Doğrulaması
- **Yaşlı karakter tasarımı:** Yaşlı bekçi/dede görselde net okunur: belirgin beyaz/kır sakal+bıyık, alın/göz çevresi yaş çizgileri, yıpranmış denizci şapkası, kalın denizci/yağmurluk montu. Sakal/çene maskesi yüze tam oturur; katman kayması, beyaz yama/maske taşması, şapka-saç kopukluğu kesinlikle olmaz. Yaşla çelişen genç/düz yüz çizgisi kullanılmaz.
- **Metin-altyazı-ses uyumu:** Altyazı = seslendirme kelime kelime aynıdır; ilk kelime kırpılmaz (her sesin başına kısa sessizlik koruması). Altyazılar cümle ortasında anlamsız kopukluklarla bölünmez; doğal okuma akışına göre cümle/semantik bloklar hâlinde verilir. Kapanış sesi ile A/B kartları birebir örtüşür.
- **Tempo:** Hiçbir ekran (mesaj/telsiz dahil) 8-9 sn hareketsiz kalmaz; mesaj ekranı en fazla 3-4 sn tutulur, satır satır akış/yazım veya kamera/ses hareketi eklenir. Seslendirme bitince 2-3 sn boş/donuk kapanış bırakılmaz; son kare ses+aksiyonla senkron biter.
- **İletişim tekilliği:** Hikâyede "telsiz" deniyorsa ekranda gerçekçi telsiz/sesli çağrı arayüzü olur; telsiz başlığı altında "okundu" tikli yazılı sohbet balonu gösterilmez. Işık/mekân mantığı tutarlı kurulur (fener tek ışık, gemi ışıkları bekçiye dönük, merdiven sesi kopukluksuz bağlanır).
- **Ön üretim doğrulaması:** Çıktıdan önce senaryo-altyazı-sahne süreleri-karakter özellikleri-iletişim arayüzü çelişkisi otomatik kontrol edilir; çelişki giderilmeden üretim tamamlanmaz.

### 4.7 Yorum Yanıtı Dili
- Instagram yorumlarına **karakter ağzından (Mert vb.) asla yanıt verilmez**. Yanıtlar her zaman **yapımcı/sayfa adına** (2D Stüdyo) doğrudan ve net yazılır. Hata bildirimi (ses, kapak, yazım) karakter sesiyle değil, yapımcı olarak kabul + düzeltme bilgisiyle yanıtlanır.

### 4.5 Görsel Mantık ve Sahneleme Kuralları (Bölüm 1 ve Sonrası)
- **Ekran Kararması Yasağı:** Sahne geçişlerinde veya gerilim anlarında (örn. `00:10`) ekran asla simsiyah yapılmaz. Karakter not okurken doğrudan el yazısı nota yakın plan (close-up) yapılır, atmosfer ve gerilim görsel olarak devam eder.
- **Göz Takibi ve Yüz Temizliği:** Karakterin yüz hatları temiz çizilir, sol yanak ve çene hattında siyah saç/gölge yaması oluşamaz. Karakter robot gibi dümdüz kameraya bakmaz; sahnedeki nesnelere (kutuya, mesaja, nota, kapıya) bakar, yalnızca izleyiciye çağrı yapılan final seçim anında doğrudan kameraya döner.
- **Telefon ve Aksesuar Oranları:** Telefon boyutu insan eli oranına uygun (küçültülmüş) çizilir; parmaklar ekranın ortasına rastgele yayılmaz, telefonun yan kenarlarını saracak şekilde kavrar.
- **Final Ekranı Düzeni (A/B Seçim Alanı):** A ve B butonları karakterin, yüzün veya kutunun üzerine kesinlikle binmez. Karakter ekranın üst yarısına yerleştirilir, A ve B butonları alt-orta güvenli alana (`y: 1100-1550`) konumlandırılır ve bu esnada alt altyazı kutusu gizlenerek görsel çakışma tamamen engellenir.

