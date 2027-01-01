"""Hindi in Devanagari written in Latin letters the way Hinglish is typed (app/hinglish.py)."""
import pytest

from app.hinglish import Vocabulary, english_sound, to_hinglish, word

# The English Bite whose Hindi (Hy-MT3, 31 Dec 2026) is written in Latin letters below.
SOURCE = ("How to switch a warehouse to LED lighting\n"
          "Sharma Logistics cut lighting costs by two-thirds by switching its Pune warehouse to LED.\n"
          "Walk the site to count every fitting and note the wattage.\n"
          "Ask two or three suppliers for a quote and a sample fitting.\n"
          "Tata and Maruti plan LED as standard on entry cars from 2027.\n"
          "Suppliers say halogen bulbs will be gone from new cars within five years.")


@pytest.fixture(scope="module")
def vocab():
    return Vocabulary(SOURCE)


@pytest.mark.parametrize("hindi, hinglish", [
    ("जल्दी से टेस्टिंग शुरू करें", "Jaldi se testing shuru karein"),
    ("खरीदना सस्ता है", "Kharidna sasta hai"),
    ("सप्लायर्स कहते हैं कि नई कारों से हैलोजन बल्ब पाँच साल के भीतर हट जाएँगे।",
     "Suppliers kahte hain ki nayi cars se halogen bulb paanch saal ke bheetar hat jayenge."),
    ("शर्मा लॉजिस्टिक्स ने अपने पुणे वेयरहाउस को LED में बदलकर लाइटिंग लागत को दो-तिहाई कम की",
     "Sharma Logistics ne apne Pune warehouse ko LED mein badalkar lighting laagat ko do-tihai kam ki"),
    ("दो या तीन सप्लायर्स से कोटेशन और सैंपल फिटिंग मांगें।", "Do ya teen suppliers se quotation aur sample fitting maangen."),
    ("साइट पर घूमकर हर फिटिंग की गिनती करें और वॉटेज नोट करें।",
     "Site par ghoomkar har fitting ki ginti karein aur wattage note karein."),
    ("टाटा और मारुति 2027 से एंट्री कारों में एलईडी को मानक बनाने की योजना बना रहे हैं।",
     "Tata aur Maruti 2027 se entry cars mein LED ko maanak banane ki yojna bana rahe hain."),
    ("भारतीय कार निर्माता अधिक बजट मॉडलों में एलईडी लैंप लगा रहे हैं।",
     "Bhartiya car nirmata adhik budget models mein LED lamp laga rahe hain."),
])
def test_hindi_reads_as_hinglish(vocab, hindi, hinglish):
    assert to_hinglish(hindi, vocab) == hinglish


def test_the_a_hindi_does_not_say_is_left_out():
    assert [word(w) for w in ("घटने", "कहते", "बदलकर", "समझदार")] == ["ghatne", "kahte", "badalkar", "samajhdar"]
    # but not after r, y or v in a cluster, nor in -iya
    assert [word(w) for w in ("मित्र", "भारतीय")] == ["mitra", "Bhartiya"]


def test_hindi_words_are_not_taken_for_english():
    # the same consonants as an English word, but Hindi's own t and d (त द), not ट ड: never
    # a loanword. Measured over 615 Hindi and Marathi words of the samples, the tests and Hy-MT3's
    # Hindi of the sample articles (1 Jan 2027).
    for hindi, english in (("स्त्री", "store"), ("ख़रीद", "card"), ("भीतर", "battery"), ("ईमानदार", "manager"),
                           ("मधील", "model"), ("कर", "car"), ("हट", "at"), ("मांगें", "manager")):
        assert word(hindi, Vocabulary(SOURCE + " store card battery manager model at")) != english
    v = Vocabulary("We opened in Satara after the ban. Buyers, previous users, banks and equipment for hiring.")
    for hindi, english in (("बनाकर", "bank"), ("बना", "ban"), ("शिपमेंट", "equipment"), ("सोर्स", "users"),
                           ("भरोसा", "buyers"), ("परिवहन", "previous"), ("रंग", "hiring"), ("स्त्री", "Satara")):
        assert word(hindi, v).casefold() != english.casefold()
    # a Hindi plural ending on a Hindi word is not an English plural
    assert [word(w) for w in ("दिनों", "हमें")] == ["dinon", "hume"]


def test_english_words_go_back_to_their_spelling():
    v = Vocabulary()
    assert [word(w, v) for w in ("मार्केट", "पैकेजिंग", "टेक्नोलॉजी", "ट्रेनिंग", "प्लांट", "फ़ैक्ट्री", "ब्रांड", "रिटेल",
                                 "ऑनलाइन", "मैनेजर", "स्टार्टअप", "फिटिंगों")] == [
        "market", "packaging", "technology", "training", "plant", "factory", "brand", "retail",
        "online", "manager", "startup", "fittings"]
    assert word("पैकेजिंग", v) != "picking"          # the word with exactly its sounds wins


def test_names_keep_the_bites_spelling_and_capitals(vocab):
    assert to_hinglish("शर्मा लॉजिस्टिक्स", vocab) == "Sharma Logistics"
    assert to_hinglish("मारुति", vocab) == "Maruti"   # Hindi's own t, as Indian names often have
    # an everyday word that starts a sentence in English is not a name
    assert to_hinglish("नए सप्लायर्स", vocab) == "Naye suppliers"


def test_a_name_with_s_for_sh_and_ch_is_still_the_name():
    v = Vocabulary("Solar chillers near Nashik. GreenPack opened its plant in Chakan, Pune.")
    assert to_hinglish("नासिक के पास चकन और चाकण", v) == "Nashik ke paas Chakan aur Chakan"


def test_a_place_in_a_bite_written_in_hindi_is_spelt_as_in_english():
    # no English text to copy from: the list of Indian places (app/places_hi.tsv)
    assert to_hinglish("GreenPack ने पुणे के चाकण में प्लांट खोला। नासिक और रायबरेली में भी।") == \
        "GreenPack ne Pune ke Chakan mein plant khola. Nashik aur Raebareli mein bhi."
    # a place that is also a common Hindi word stays the word (मंडी market, वैर enmity, गुना times)
    assert to_hinglish("मंडी में दो गुना, वैर नहीं") == "Mandi mein do guna, vair nahi"
    # the Bite's own spelling wins over the list
    assert to_hinglish("नासिक", Vocabulary("Solar chillers near Nasik.")) == "Nasik"


def test_formal_hindi_goes_back_to_the_bites_english_word():
    # Hy-MT3 on staging, 1 Jan 2027, for an English Bite in Hinglish
    v = Vocabulary("GreenPack opens second Pune plant with 120 jobs\n"
                   "It makes 4.5 tonnes of compostable packaging a day.\n"
                   "Start testing early with suppliers to keep the market zone ready.")
    assert to_hinglish("GreenPack ने पुणे में दूसरा संयंत्र खोला। प्रतिदिन 4.5 टन कम्पोस्टेबल पैकेजिंग।", v) == \
        "GreenPack ne Pune mein doosra plant khola. Roz 4.5 ton compostable packaging."
    assert to_hinglish("बाज़ार क्षेत्र को तैयार रखने के लिए आपूर्तिकर्ताओं के साथ जल्दी ही परीक्षण शुरू करें।", v) == \
        "Market zone ko taiyar rakhne ke liye suppliers ke saath jaldi hi testing shuru karein."
    # with no such English word in the Bite (a Bite written in Hindi), the Hindi word stays
    assert to_hinglish("नया संयंत्र, बाज़ार में") == "Naya sanyantra, bazaar mein"


def test_the_models_own_plural_of_an_english_word(vocab):
    assert to_hinglish("हैलोजन बलबूंदें बदलें", vocab) == "Halogen bulbs badlen"


def test_the_rest_is_kept_as_written():
    assert to_hinglish("GreenPack ने FY26 में ₹६.८ करोड़ कमाए।") == "GreenPack ne FY26 mein ₹6.8 crore kamaye."
    assert to_hinglish("एलईडी और जीएसटी") == "LED aur GST"
    assert to_hinglish("रोज़ 4.5 टन। अगला कदम केन्या है।\n• इसमें 120 लोग") == "Roz 4.5 ton. Agla kadam Kenya hai.\n• Isme 120 log"


def test_english_sounds():
    assert english_sound("lighting") == "lTng" and english_sound("quotation") == "kTSn"
    assert english_sound("budget") == "bjT" and english_sound("method") == "mtD"     # th is Hindi's थ
    # ch is च, but a k in school, technology and chemical
    assert [english_sound(w) for w in ("Chakan", "chain", "school", "technology", "chemical")] == \
        ["Ckn", "Cn", "skl", "Tknlj", "kmkl"]


def test_an_m_before_p_is_written_either_way():
    assert word("कम्पोस्टेबल", Vocabulary()) == word("कंपोस्टेबल", Vocabulary()) == "compostable"


def test_cold_chain_in_a_bite_written_in_hindi():
    # staging, 1 Jan 2027: "naya kold chen plant"
    assert to_hinglish("नया कोल्ड चेन प्लांट, कोल्ड चेनों में") == "Naya cold chain plant, cold chains mein"


NASHIK = ("Nashik dairy adds solar coolers\nA Nashik dairy installed compostable packaging and solar-powered "
          "milk coolers at three collection centres. Testing with suppliers starts in March.")


def test_a_word_that_starts_a_sentence_of_the_bite_is_not_a_name():
    v = Vocabulary(NASHIK)
    assert "Testing" not in v.names and {"Nashik", "March"} <= v.names
    # the translator kept "Testing" in Latin letters, with the capital of the Bite's sentence
    assert to_hinglish("सप्लायर्स के साथ Testing मार्च में शुरू होगी।", v) == \
        "Suppliers ke saath testing March mein shuru hogi."
    assert to_hinglish("टेस्टिंग मार्च में। Testing अब।", v) == "Testing March mein. Testing ab."


def test_collection_centres_and_solar_powered():
    v = Vocabulary(NASHIK)
    # formal Hindi (staging, 1 Jan 2027: "sangrah kendron", "solar-shakti")
    assert to_hinglish("तीन संग्रह केंद्रों पर सौर-शक्ति वाले कूलर", v) == \
        "Teen collection centres par solar-powered wale cooler"
    # the English words as Hindi writes them: alike when typed (kalekshan, kolekshan)
    assert to_hinglish("तीन कलेक्शन सेंटरों पर सोलर-पावर्ड कूलर", v) == "Teen collection centres par solar-powered cooler"
    # with no such word in the Bite, the Hindi stays
    assert to_hinglish("केंद्र सरकार की शक्ति") == "Kendra sarkar ki shakti"
    # a short word alike as typed is not swapped (साइट is site, not city)
    assert to_hinglish("नई साइट", Vocabulary("the city")) == "Nayi site"


def test_the_flapped_d_is_typed_d():
    # ड़ and ढ़ as people type them: jode, thoda, padhai (staging, 1 Jan 2027: "jore gaye")
    assert to_hinglish("सोलर कूलर जोड़े गए। थोड़ा पढ़ाई, लड़की, सड़क, बढ़ा।") == \
        "Solar cooler jode gaye. Thoda padhai, ladki, sadak, badha."
