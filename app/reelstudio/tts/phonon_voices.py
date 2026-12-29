"""Phonon 31M (Gradium, 2026): the voice list and the pinned files. Run by the ptts package on the CPU.

Only the 31M English model and its voices are Apache 2.0. The other Phonon sizes are CC BY-NC (non-commercial),
so don't swap them in. A saved voice is its place in VOICES: add new ones at the end, never reorder."""
F, M = "Female", "Male"
US, UK = "English (US)", "English (UK)"
MODEL_URL = "https://huggingface.co/gradium/phonon-31m-en/resolve/a924866d9e6e2ad91fc3c797d3ef28587f021026/"
VOICE_URL = "https://huggingface.co/gradium/phonon-voices/resolve/6eb682034a8b7ddf8b0cc14664975b93f1bcb403/voices/"
MODEL_FILES = ("model.q8.gguf", "config.json", "tokenizer.json", "LICENSE")

# (name, gender, file, accent)
VOICES = [
    ("Zoey", F, "NbpkqMVS3CJeq2j8", US),
    ("Juniper", F, "NIWIOv5vTi5eRMj8", US),
    ("Everly", F, "vjFyp2BcCyTlUmYb", US),
    ("Harper", F, "4SZHfMpw-p46Ywgs", US),
    ("Hadley", F, "bXwrkHhURL1VFJdG", US),
    ("Delia", F, "nGzMHMPAWGaJFHOo", US),
    ("Easton", M, "LMDIYE0Oa377Qh6Z", US),
    ("Micah", M, "40QrMVgAxFiUnP9f", US),
    ("Trevor", M, "0zLApsZfVLLNaEGl", US),
    ("Russell", M, "_6Aslh2DxfmnRLmP", US),
    ("Preston", M, "qIxlZ7Ei8KvWlyQH", US),
    ("Miles", M, "d9XCyhjo4JhkHF1d", US),
    ("Sterling", M, "6MFfc37kq0sBjBjy", US),
    ("Marlowe", F, "Bla6SbVMczYnOhfK", US),
    ("Brooklyn", F, "D6COLz20Hw7uh3UK", US),
    ("Maeve", F, "6PWnV0Nq4wu7RVBT", UK),
    ("Freya", F, "GgfEkEJtxZR7gnpy", UK),
    ("Pippa", F, "uem82D50GRv2Dwma", UK),
    ("Elodie-Rose", F, "y9bQqIDnyxwqK01t", UK),
    ("Imogen", F, "gDT1nz7Ie36ZhL-C", UK),
    ("Lottie", F, "m9MxpY6IUGXtWp76", UK),
    ("Alfie", M, "X6NceqF285Gr04gb", UK),
    ("Hugh", M, "YyKcxPG7iIgS3jsK", UK),
    ("Edwin", M, "zUCxzrOrugTSis03", UK),
    ("Spencer", M, "JOW0vchyswkQUMDS", UK),
    ("Toby", M, "dME3IWyZBvmh1n1q", UK),
    ("Teddy", M, "Zn7g6NxLqXlJb7Qi", UK),
    ("Bryony", F, "gfP44RlHwr2kEwk7", UK),
    ("Reuben", M, "CF0NgaMwHMMrHZn0", UK),
    ("Tilly", F, "4rdlkbxRv4m3UQTW", UK),
    ("Captain Silas", M, "xPDpsV3F592srkjA", "Character: pirate"),
    ("Morwenna", F, "nOykTmcH9ydsGGIc", "Character: siren"),
    ("Old Mortlake", M, "lX3LavMNdlIbgEHH", "Character: gravedigger"),
    ("Azgorath", M, "dGyGDKo2osj7h3s7", "Character: demon"),
    ("The Thing", M, "GXaSqMEmOg12OIYb", "Character: monster"),
    ("Vyrmathrax", M, "xO8xQo3BrB8FuI6J", "Character: dragon"),
    ("Grub", M, "cYtsRSxV5q9IMehn", "Character: ogre"),
    ("Master Aldric", M, "gSgG5Tor0GPEnqzC", "Character: wizard"),
    ("Snow Queen", F, "NIWoEurJHMJjyUTe", "Character: ice queen"),
    ("Sir Bramwell", M, "y2eiKxtQo2B67deU", "Character: knight"),
    ("Fairy Godmother", F, "QXNr0SvkukLB4wPq", "Character: fairy godmother"),
]


def cpu_ok():
    """ptts is built for processors with AVX2 (2013 on); an older one would crash the whole app."""
    import os
    if os.name != "nt":
        return True
    try:
        import ctypes
        return bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(40))   # PF_AVX2_INSTRUCTIONS_AVAILABLE
    except Exception:
        return False


def pace(rate):
    """The voice's speed setting (percent) -> Phonon's own pace control. Past 1 either way it garbles words, which
    works out at about 30% faster or slower."""
    return max(-1.0, min(1.0, -rate / 30))
