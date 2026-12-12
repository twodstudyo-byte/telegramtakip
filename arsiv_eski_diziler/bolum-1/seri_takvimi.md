# INTERAKTIF REELS DIZI TAKVIMI — twodstudyo

> Kural: Her dizi 5 bolum. Diziler numarayla degil ADIYLA anilir ve
> kategorilenir (klasor, kapak rozeti, baslik, raporlama dizi adini kullanir).
> Her gun 18:00 (Europe/Istanbul) BIRKAC DIZIYE birden yeni bolum gelir:
> baslamamis dizide BOLUM 1 (premiyer), devam eden dizide SIRADAKI BOLUM.
> Bolum sonu A/B oylamasi ilgili dalini belirler; final cagrisi sesli olarak
> harfsiz, dogrudan soru cumlesiyle iletilir. Konuk takipci her dizide 1 kez
> senaryoya girer. Dizi durumu hikaye_durumu.json icinde series_status
> altinda (dizi adi anahtariyla) izlenir. Bolum suresi 45-55 sn;
> her bolum kurulum-detay-eskalasyon-doruk akisiyla anlam butunlugu tasir.

## 03:14 İSİMSİZ KUTU (aktif)
- B1 ✅ viral: Kapiya birakilan isimsiz kutu; not Mert'in kendi el yazisi.
  A: Kutuyu hemen ac! / B: Kapiyi kilitle ve saklan!
- B2: Kazanan dala gore (2-A acilis / 2-B kilitleme). Kapi kolu iner.
- B3: 10 yil sonraki Mert ile canli baglanti; kutunun icindeki "kendi kalp atisi".
- B4: Kapidakiler iceri girmeye calisir; ayna sahnesi (yansima gec kalir).
- B5 (final): Iki Mert yuzlesir; izleyici son kez A/B ile akibeti secer.

## AYNADAKİ YABANCI
- B1: Mert, aynadaki yansimasinin gulumseyip ona bakmadigini fark eder.
  A: Aynayi kir! / B: Yansimayla degis!
- B2: Yansima buhulu aynaya adini yazar; Mert aynayi kirar ya da degisir.
- B3: Kirilan ayna parcalari ayni yansimayi gosterir; sayi cogalir.
- B4: Yansima disari cikmak icin mesaj yazar (buharli ayna).
- B5: A/B: Aynayi tamamen yok et / Yansimayla kalici degis.

## EMANET DOLABI (Sensec tekniğiyle ilk özgün dizi)
- B1: Gece istasyonunda 13 numaralı dolap titrer; içinde Mert'in ceketi ve kendi numarasından çalan telefon.
  A: Dolabi ac! / B: Gorevliye guven!
- B2: Secime gore dolap acilir ya da gorevli gercegi soyler.
- B5 (final): Dolabin icindeki Mert ile yuzlesme; kime guvenilecegi secilir.

## DENIZ FENERI BEKÇISI (farklı karakter profili + fener seti)
- B1: Gece 04:44, sis cani susar, deniz sessizlesir; yasli bekci ve telsizdeki torunu.
  A: Merdivenden in! / B: Isigi yak ve bekle! (kimine guveneceksin?)
- B2: Secime gore asagi inis ya da isigi yakip bekleyis; gemideki torun yaklasir.
- B5 (final): Bekci ile asagidaki "kendisi" yuzlesir.

## GELECEKTEN FOTOGRAF
- B1: Telefonuna, uyurken cekilmis kendi fotografi gelir. Ikinci karede gozleri acik bakar.
  A: Fotografiniza bak! / B: Telefonu kir ve kac!
- B2: Fotografaktaki Mert yataktan kalkar; gercek Mert kacmaya calisir.
- B3: Her yeni kare gelecegi 1 dakika ilerletir; odadaki "sey" gorunur olur.
- B4: Fotografin cekildigi aci artik odanin ici degil, fotografin icidir.
- B5: A/B: Kadraja gir / Kamerayi kapat.

## SON BILDIRIM
- B1: Telefon ekranina tanimadik bildirim: "Az sonra dusuleceksin. Merak etme."
- B2: Bildirimler kazalari 1 dakika onceden haber verir.
- B3: Son bildirimde kendi adi ve bugunun tarihi.
- B4: Bildirimi susturmak imkansizlasir.
- B5: A/B: Telefona bakmaya devam et / Telefonu kir ve kac.

## KAYIP 12. KAT
- B1: Asansorde olmayan 12 tusuna basilir; kat plani degisir.
- B2: 12. katta kendi dairesi; kapida kendi adi.
- B3: Kapi araligindan kendi sesi: "Hemen asansore don."
- B4: Binanin kat sayisi her bisesinde artar.
- B5: A/B: 13. kata cik / Asagi in ve kos.

## SON SEFER: 04:12
- B1: Gece 04:12'de son metro; tren hiçbir durakta durmuyor. Anons Arda'yı isimle
  çağırıp "aranızdaki sahtekarı bulun" der, vagon kırmızıya döner. Selim biletin
  isimsiz olduğunu söyler, Defne üniformanın sahte olduğunu ve cepte kanlı anahtar
  olduğunu iddia eder.
  A: Kontrolör Selim'in yanına git! / B: Defne'ye inan ve anahtarı al!
- B2: Kazanan dala göre; tünel çıkışı ya kontrolörün ya da Defne'nin hikâyesini
  doğrular — ve tren bir sonraki durakta durmadan geçer.
- B3: Anahtar hangi kapıyı açıyor? (İsimsiz Kutu evrenine selam veren kapı.)
- B4: Arda sahtekarın kendi olduğunu fark eder; biletinde kendi adı yoktur.
- B5 (final): A/B: Treni durdur / Son durağa kadar git.

## Gunluk akisa notlar
- Her bolum: Groq senaryo + ElevenLabs (eleven_v3, 0.22/0.80) + %12 fon/yagmur
  + 0.25sn padding + anti-takilma ses + Montserrat altyazi (3-4 kelime blok,
  finalde altyazi gizli) + kapak (DIZI ADI • BOLUM N rozeti + vurucu baslik).
- AGENTS.md §4.1-§4.9 tum dizilerde gecerli: spam korumasi, gunun takipcisi,
  yapimci sesiyle canli yanitlar, harfsiz sesli final sorusu.
