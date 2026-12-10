/* StockLens Books - the ONE place that holds book information.
   To add a book: append one object to the list below. The navigation, the page and the filters read this list; nothing else needs to change.
   Rules: an empty string ("") means "not available". An empty link is never shown as a working button and is never replaced by a guess.
   Do not add a book, price, rating, review or release date that is not confirmed. */
window.STOCKLENS_BOOKS = [
  {
    id: "paise-ki-samajh",
    title: "पैसे की समझ, अमीरी की राह",
    subtitle: "कमाई, बचत और निवेश से बेहतर भविष्य की ओर",
    author: "Dev Chandrakar",
    language: "Hindi",
    languageCode: "hi",
    category: "Personal Finance and Investment Education",
    format: "Digital eBook",
    cover: "img/paise-ki-samajh-cover.jpg",
    coverAlt: "पुस्तक का कवर: पैसे की समझ, अमीरी की राह — कमाई, बचत और निवेश से बेहतर भविष्य की ओर, लेखक Dev Chandrakar",
    description: "कमाई, बचत और निवेश को सरल हिंदी में समझाने वाली शैक्षिक पुस्तक: घर के बजट और इमरजेंसी फंड से लेकर म्यूचुअल फंड, कंपनी के वित्तीय विवरण, अनुपात, वैल्यूएशन, स्क्रीनिंग, टेक्निकल एनालिसिस और जोखिम प्रबंधन तक।",
    price: 199,
    currency: "INR",
    priceNote: "Payhip संस्करण की कीमत",
    structure: { parts: 11, chapters: 56, appendices: 15 },
    topics: [
      "Personal finance",
      "Budgeting and saving",
      "Emergency funds",
      "Insurance",
      "Mutual funds",
      "Stock market fundamentals",
      "Financial statements",
      "Fundamental analysis",
      "Financial ratios",
      "Valuation",
      "Technical analysis",
      "Risk management",
      "AI in financial education"
    ],
    payhipUrl: "https://payhip.com/b/IT3sJ",
    sampleUrl: "https://payhip.com/preview/IT3sJ",
    amazonKindleUrl: "",
    paperbackUrl: "",
    officialSiteUrl: "https://devstockmarket-academy.pages.dev/",
    publicationStatus: "published",
    availabilityStatus: "available",
    editions: ["Digital eBook (Payhip)"]
  },
  /* English Edition - PREPARED, NOT PUBLISHED. books.js shows only books whose publicationStatus is "published",
     so this entry is invisible on the site until the author approves it.
     To publish: fill in the confirmed English title, subtitle, description, cover, price and the Payhip links,
     then change publicationStatus to "published" and availabilityStatus to "available".
     Every empty field is waiting for the author's confirmation; nothing here is a guess. */
  {
    id: "paise-ki-samajh-english",
    title: "",
    subtitle: "",
    author: "Dev Chandrakar",
    language: "English",
    languageCode: "en",
    category: "Personal Finance and Investment Education",
    format: "Digital eBook",
    cover: "",
    coverAlt: "",
    description: "",
    price: "",
    currency: "INR",
    priceNote: "",
    structure: { parts: 11, chapters: 56, appendices: 15 },
    topics: [
      "Personal finance",
      "Budgeting and saving",
      "Emergency funds",
      "Insurance",
      "Mutual funds",
      "Stock market fundamentals",
      "Financial statements",
      "Fundamental analysis",
      "Financial ratios",
      "Valuation",
      "Technical analysis",
      "Risk management",
      "AI in financial education"
    ],
    payhipUrl: "",
    sampleUrl: "",
    amazonKindleUrl: "",
    paperbackUrl: "",
    officialSiteUrl: "https://devstockmarket-academy.pages.dev/",
    publicationStatus: "draft",
    availabilityStatus: "not-available",
    translationOf: "paise-ki-samajh",
    editions: []
  }
];
