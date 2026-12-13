# 2D Stüdyo — Profesyonel Üretim Standardı (tek kaynak)

> Bu dosya eski §4.1–§4.17 maddelerinin sadeleştirilmiş, çelişkisiz hâlidir.
> Çelişki çıkarsa bu dosya + en son kullanıcı talimatı geçerlidir.

## 1. Format ve güvenli alan
- Tüm videolar: **1080×1920 (9:16), 60 FPS**.
- Üstten 250 px, alttan 320 px güvenli bölge: arayüz elemanları metni kapatmaz.
- Altyazı/konuşma pencereleri sabit kapsayıcıda (`max-width: %85` muadili); taşma/kayma yok.

## 2. Tipografi ve metin–ses birliği
- Ekrandaki altyazı = ElevenLabs seslendirmesi = telefon mesajı metni: **kelime kelime aynı, tam cümle**.
- `[whispers]`, `[gasps]` gibi etiketler yalnızca ses metninde; ekranda asla görünmez.
- Altyazılar cümle ortasında kopuk parçalanmaz; doğal okuma bloklarıyla verilir.
- İlk kelime kırpılmaz (ses başına 0,12 sn koruma), her sesin sonuna **0,25 sn** sessizlik eklenir (son hece kesilmez).

## 3. Senaryo standardı (her yeni bölüm)
- Süre: **45–55 saniye**, 88–112 kelime, **9 replik** (6 görsel sahne 0–5; aynı görsel
  sahne birden çok repliği taşıyabilir, shot sırası azalmayacak şekilde tekrarlanır).
- İlk 3 saniyede güçlü kanca (şok/iddia). İki karakter arasında şüphe/çatışma
  (biri uyarır, diğeri inanmaz) ve şok final.
- Bölüm 2+ açılışı önceki A/B seçiminin **sonucuyla** başlar ("Siz A dediniz…" vb.);
  kazanan yoksa oy çoğunluğu, o da yoksa önceden tanımlı varsayılan dal kullanılır
  ve logda belirtilir — seçim uydurulmaz.
- Final çağrısı seslendirmede **doğrudan soru cümlesiyle** sorulur ("… yapıyor musunuz?
  Yorumlara yaz!"). Seslendirmede "A mı B mi" kullanılmaz. Görsel A/B kartları son
  saniyelerde, karakterin/yüzün üzerine binmeden, altyazı gizliyken gösterilir.
- Konular/formüller başka sayfalardan kopyalanmaz; üretim tekniği özgündür.
- Diziler "Seri 1/2" diye anılmaz: her dizinin adı vardır (örn. "KAYIP FREKANS"),
  klasör/başlık/rozet/raporlama bu adı kullanır ("DİZİ ADI • BÖLÜM N").
- Dinamik ilerleyiş: sıradaki bölüm numarası ve adı sabit değildir;
  `hikaye_durumu.json`'dan çözülür (son yayınlanan + 1). Yayın sıfırlanması/oylar
  yayından sonra producer tarafından yeni bölüme geçirilir, eski durum `gecmis_bolumler`e yazılır.

## 4. Dinamik karakter ve sahne tasarımı (her dizi farklı)
- Sabit varsayılan karakter (Mert) kullanılmaz. Her yeni dizide
  `hikaye_durumu.json` içine `karakter_profili` + `sahne_paleti` üretilir
  (LLM → deterministik yedek); yoksa producer ilk çalışmada üretir:
  - `ana_karakter`: isim, yas_grubu (genc/orta/yasli), cinsiyet, sac_stili, sac_rengi (#hex),
    sakal_biyik, kiyafet_tipi, kiyafet_rengi (#hex), aksesuar (şapka/gözlük/yelek…)
  - `ikinci_karakter`: isim, rol, gorunum_ozeti (şüphe/diyalog için)
  - `mekan_paleti`: mekan_adi, ana_arka_plan_rengi (#hex), tek_isik_kaynagi_rengi (#hex),
    atmosfer_efekti (yagmur/sis/ekran_pariltisi/fener)
  - `rig_profil_anahtari`: o klasördeki `mert_rig.PROFILES` anahtarlarından biri.
- Çizim motoru bu profili **okuyarak** çizer: render, rig paletini (saç/kıyafet
  renkleri, şapka/sakal) profilden alır; sahne renk derecesini ve tek ışık halesini
  `sahne_paleti`nden uygular. Yaşlı karakterde beyaz/ kır sakal+bıyık, yaş çizgileri
  ve yıpranmış şapka net okunur; katman kayması/maske taşması olmaz.
- Her dizinin karakter profili ve sahne seti/paleti kendi klasöründe tanımlıdır;
  aynı kukla/arka plan tüm dizilerde tekrarlanmaz.

## 5. Ses standardı ve STT kapısı
- ElevenLabs `eleven_v3` (yedek v2): **stability 0.30, style 0.75** (`make_audio.STABILITY`).
  Düz/robotik okuma kabul edilmez; takılma (stutter) yasaktır — duraklama sıkıştırma
  yumuşak (keep ≥ 0,12 sn), tempo bükme varsayılan kapalı.
- Replikler üst üste sıkıştırılmaz: kritik cümleler öncesi/sonrası 0,4–0,8 sn nefes payı.
- Miks: yağmur/fon konuşma RMS'inin en az 18 dB altında (~%12), ducking uygulanır;
  SFX (gök gürültüsü, bildirim, kapı kolu…) ve gerilim anlarında ani sessizlik kesmeleri.
- **STT/Whisper kapısı zorunludur:** ses adımından sonra `src/transcribe_check.py`
  her repliği Groq Whisper (yedek ElevenLabs Scribe) ile yazıya döküp metinle
  karşılaştırır (normalize benzerlik ≥ 0,90). Hatali replik otomatik yeniden
  seslendirilir (maks. 3 deneme); %100 geçmeden **ve** süre 45–55 sn olmadan
  (yeni bölümde) render alınmaz. Sağlayıcı yoksa süreç fail-closed durur.
  Rapor: `stt_raporu.json`. Bu kapı yalnızca bilinçli `--stt-atla` ile geçilir.

## 6. Görsel ve kurgu kuralları
- Atmosfer: karanlık sinematik palet (gece mavisi/kömür grisi), **tek güçlü ışık kaynağı**
  (fener/lamba/ekran/ay). Aydınlık/karmaşık arka plan yok; siyah ekran karartması yok
  (geçişte doğrudan yeni açı/yakın plana kesilir).
- Karakterler sade, net, ifadeli 2D yüzler: gölge yaması yok, belirgin kaş mimikleri,
  bakışlar konuşulan/ bakılan nesneye (sadece final çağrısında kameraya).
  Yüzde kaş üstü ten rengi şerit yok; şokta el yüze gitmez (eller yana açılır, gözler büyür).
- Telefon el oranına uygun, parmaklar yan kenarları sarar. Zemin öğeleri düz
  perspektifli basamak/iz lekesiyle; havada silindir/oval illüzyonu yok.
- Tempo: hiçbir ekran 2 sn'den uzun tamamen hareketsiz kalmaz (mesaj ekranları ≤4 sn);
  her cümlede açı değişir (geniş → yakın → nesne detayı → tepki), hafif kamera/ışık/
  mikro hareket sürekli. Poz/konum sebepsiz sıçramaz; rastgele çizim artığı bırakılmaz.
- İletişim tekilliği: "telsiz" deniyorsa gerçek telsiz arayüzü; ışık/mekân mantığı tutarlı.
- Üst güvenli bölgede dizi adı + bölüm rozeti; altta sade koyu şeritte Montserrat altyazı.

## 7. Üretim akışı ve doğrulama
- Sıra: senaryo (+profil) → ses → **STT/süre kapısı** → render → kapak → önizleme/yayın.
  Kod sonrası Playwright/stills ile sahne görüntüsü alınır; metin kayması/hiza hatası
  kullanıcıya sorulmadan düzeltilir.
- Kapak en dramatik, altyazısız temiz kareden; başlık yeni senaryonun başlığıdır
  (bölüm 1 kilidi: "KUTUDAN NE ÇIKTI?").
- Beceriler: karakter `@karakter-tasarimi`, arka plan `@sahne-tasarimi`,
  dudak/ses `@ses-senkronizasyon`, ses üretimi `@ses-yonetimi` (ElevenLabs MCP).
- Her değişiklik `py_compile` ile doğrulanır; çıktı öncesi senaryo–altyazı–süre–
  karakter–arayüz çelişkisi kontrol edilir, çelişki giderilmeden üretim tamamlanmaz.

## 8. Bulut, Telegram ve yorumlar
- GitHub Actions: yorum hattı her 30 dk (`otomatik.yml`); günlük bölüm her akşam
  **20:00 TR** (cron 17:00 UTC) ve manuel `Run workflow` (`gunluk-bolum.yml`).
  İkisi de sabit bölüm almaz; sıradaki bölüm durum dosyasından üretilir,
  MP4/Rapor artefaktı yüklenir, durum repoya commitlenir. Eski diziler `arsiv_eski_diziler/` altında arşivlidir; aktif dizi `outputs/kayip-frekans/` (KAYIP FREKANS).
- Yeni video önce Telegram onayı: mp4 + kapak admin'e (`@ayasi2bot`,
  `TELEGRAM_ADMIN_ID`) gönderilir ("Onaylıyor musun, yoksa değiştireyim mi?").
  "Onayla/Yayınla" → yayın; düzeltme isteği → yeni sürüm; **2 saat yanıtsızsa otomatik yayın**.
- `telegram_ajan.py` yalnızca `TELEGRAM_ADMIN_ID` mesajlarını işler. Model zinciri:
  **Gemini (resmi `google-genai` SDK, `gemini-2.5-flash-lite`) → Cerebras
  (`llama-3.3-70b`) → Groq → SambaNova (`Meta-Llama-3.3-70B-Instruct`) →
  Mistral (`mistral-large-latest`) → OpenRouter free** (tümünde model keşfi).
  429/500/502/503'te 1,5 sn bekleyip aynı sağlayıcı 1 kez denenir; yine düşerse
  sonraki sağlayıcıya geçilir, hepsi düşerse admin'e hata özeti uyarısı gider.
  `auto_producer.py` senaryo/profil zinciri: Cerebras → Groq → SambaNova →
  Mistral → Gemini → OpenRouter.
  **Aktif modeller:** Groq `llama-3.3-70b-versatile`, Cerebras `llama-3.3-70b`.
  Eski `llama-3.1-70b-versatile` modeli kullanılmamalıdır.
  Diğer kullanıcılar yoksayılır. (Yerel botlar production sırasında kapalı tutulur;
  bulut iş akışları önizleme gönderimini tek seferlik API çağrısıyla yapar.)
  Soru/bilgi isteklerinde uzun tanıtım veya şablon listeler yok: ilgili JSON/kod
  dosyası `dosya_oku` ile okunup yalnızca sorulan soruya kısa ve doğrudan cevap verilir.
- Yorumlar: yayınlanmış **tüm** videolar taranır; yanıtlar karakter ağzından asla
  değil, **yapımcı/sayfa sesiyle** (2D Stüdyo). Spam filtresi + idempotency
  (işlenmiş yorum ID takibi) zorunludur; aynı yoruma iki kez yanıt verilmez.
  Hata bildirimi yapımcı olarak kabul + düzeltme bilgisiyle yanıtlanır.
