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
    # a loanword. Measured over 485 Hindi and Marathi words of the samples and tests.
    for hindi, english in (("स्त्री", "store"), ("ख़रीद", "card"), ("भीतर", "battery"), ("ईमानदार", "manager"),
                           ("मधील", "model"), ("कर", "car"), ("हट", "at"), ("मांगें", "manager")):
        assert word(hindi, Vocabulary(SOURCE + " store card battery manager model at")) != english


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


def test_the_models_own_plural_of_an_english_word(vocab):
    assert to_hinglish("हैलोजन बलबूंदें बदलें", vocab) == "Halogen bulbs badlen"


def test_the_rest_is_kept_as_written():
    assert to_hinglish("GreenPack ने FY26 में ₹६.८ करोड़ कमाए।") == "GreenPack ne FY26 mein ₹6.8 crore kamaye."
    assert to_hinglish("एलईडी और जीएसटी") == "LED aur GST"
    assert to_hinglish("रोज़ 4.5 टन। अगला कदम केन्या है।\n• इसमें 120 लोग") == "Roz 4.5 ton. Agla kadam Kenya hai.\n• Isme 120 log"


def test_english_sounds():
    assert english_sound("lighting") == "lTng" and english_sound("quotation") == "kTSn"
    assert english_sound("budget") == "bjT" and english_sound("method") == "mtD"     # th is Hindi's थ
