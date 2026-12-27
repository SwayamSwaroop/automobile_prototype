"""Conservative voice domain gate for one automotive dealer.

This is a deterministic tool/HTTP guard, not a complete live-call policy
firewall. Bolna's model can respond before calling HTTP tools; additionally
configure the strict Bolna prompts in docs/BOLNA_V10_AGENT_SETUP.md.
"""

from __future__ import annotations
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class DomainDecision:
    route: str
    message: str | None = None
    requires_rag: bool = False


# Match whole Latin words (avoid 'go' inside 'going'). Devanagari is substring-based.
OFF_TOPIC = (
    r"\b(?:vegetarian|breakfast|idli|sambar|sambhar|biryani|biriyani|lunch|dinner|snack|restaurant|recipe|cooking|food|coding|programming|python|javascript|golang|compiler|weather|football|cricket|election|politics|movie|joke|stocks?|cryptocurrency)\b",
    r"नाश्त|इडली|सांभर|बिरयानी|बिरयाणी|खाना बनान|भोजन|खाना|रेस्टोरेंट|रेसिपी|कोडिंग|प्रोग्रामिंग|पाइथन|राजनीति|मौसम|क्रिकेट|फुटबॉल|फिल्म|चुटकुल",
)
AUTOMOTIVE = (
    r"\b(?:car|bike|scooter|vehicle|automobile|activa|honda|tata|maruti|hyundai|kia|suzuki|hero|yamaha|royal enfield|engine|tyre|tire|workshop|mechanic|servic(?:e|ing)|repair|maintenance|warranty|insurance|insur(?:ed|ance)|claim|policy|premium|renewal|slot|booking|appointment|job card|spare parts|mileage|test drive|showroom|loan|emi|road tax|registration|rc|puc|pickup|drop)\b",
    r"गाड़ी|गाड़ी|कार|बाइक|स्कूटर|सर्विस|इंश्योरेंस|बीमा|पॉलिसी|प्रीमियम|क्लेम|रिन्यू|वारंटी|बुकिंग|स्लॉट|मरम्मत|वर्कशॉप|इंजन|टायर|माइलेज|शोरूम|गैराज|पिकअप|ड्रॉप|अपॉइंटमेंट|कीमत",
)
PRICE = r"\b(?:price|pricing|cost|quotation|quote|on[ -]?road|ex[ -]?showroom|rate|charges?|premium|kitna|kitni|daam|paisa|lakh|lakhs|rupees|amount|how much)\b|कीमत|प्राइस|दाम|कितना|कितनी|कितने|रेट|प्रीमियम|खर्च|रुपये|लाख"
SLOT = r"\b(?:slot|book|booking|appointment|available|availability|tomorrow|saturday|sunday|monday|tuesday|wednesday|thursday|friday|today)\b|स्लॉट|बुकिंग|अपॉइंटमेंट|कल|परसों|आज|शनिवार|रविवार|उपलब्ध"
INSURANCE = r"\b(?:insurance|insure|renewal|premium|claim|policy)\b|बीमा|इंश्योरेंस|पॉलिसी|प्रीमियम|क्लेम|रिन्यू"
PERSONAL = r"\b(?:my|mine|mera|meri|mere|myself|status|copy|duplicate|expiry|expired|renew|renewal)\b|मेरी|मेरा|मेरे|स्टेटस|कॉपी|डुप्लीकेट|एक्सपाय|रिन्यू"
SHORT = r"^(?:hi|hello|namaste|haan|han|yes|no|okay|ok|thanks|thank you|bye|अच्छा|हाँ|नहीं|ठीक|धन्यवाद|नमस्ते|hello sir)$"

REPLIES = {
    "out_of_scope": {
        "en": "I can help only with vehicle servicing, repairs, appointments, insurance and dealership enquiries. What would you like help with?",
        "hi": "मैं केवल गाड़ी की सर्विस, मरम्मत, बुकिंग, बीमा और डीलरशिप से जुड़े सवालों में मदद कर सकती हूँ। आपको किस बारे में जानकारी चाहिए?",
        "hinglish": "Main sirf vehicle service, repair, booking, insurance aur dealership ke questions mein help kar sakti hoon. Aapko kis cheez ki help chahiye?",
    },
    "handoff_required": {
        "en": "I cannot confirm a current price or quote. I can take your request for the dealership team to check and contact you. Would you like that?",
        "hi": "मैं अभी सही कीमत या प्रीमियम की पुष्टि नहीं कर सकती। हमारी डीलरशिप टीम जाँच करके आपको जानकारी दे सकती है। क्या आप callback request दर्ज करवाना चाहेंगे?",
        "hinglish": "Main abhi accurate price ya premium confirm nahi kar sakti. Dealer ki team check karke batayegi. Kya main callback request note karoon?",
    },
    "slot_lookup_required": {
        "en": "I can check the available service slots, but I must verify them in the workshop calendar before offering a time. What date and service type would you prefer?",
        "hi": "मैं सर्विस स्लॉट चेक कर सकती हूँ, लेकिन समय बताने से पहले वर्कशॉप कैलेंडर में जाँच ज़रूरी है। आपको कौन सी तारीख और सर्विस चाहिए?",
        "hinglish": "Main available service slots calendar mein check karungi. Aapko kaunsi date aur service type chahiye?",
    },
    "clarification_required": {
        "en": "Could you tell me which vehicle, service or insurance question you need help with?",
        "hi": "कृपया बताइए, आपको गाड़ी की सर्विस, बीमा या डीलरशिप के किस काम में मदद चाहिए?",
        "hinglish": "Aapko vehicle service, insurance ya dealership ke kis topic par help chahiye?",
    },
}


def _matches(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None


def language_of(text: str) -> str:
    from apps.rag.rag_text import detect_language

    return detect_language(text)


def evaluate(question: str) -> DomainDecision:
    q = " ".join(question.strip().split())
    lang = language_of(q)
    if not q:
        return DomainDecision(
            "clarification_required", REPLIES["clarification_required"][lang]
        )
    if any(_matches(p, q) for p in OFF_TOPIC):
        return DomainDecision("out_of_scope", REPLIES["out_of_scope"][lang])
    if not any(_matches(p, q) for p in AUTOMOTIVE):
        return (
            DomainDecision(
                "clarification_required", REPLIES["clarification_required"][lang]
            )
            if _matches(SHORT, q.lower()) or len(q.split()) <= 3
            else DomainDecision("out_of_scope", REPLIES["out_of_scope"][lang])
        )
    # All price/quotation questions including service charges, on-road prices and premiums
    # go to a human quote; RAG must never present a dynamic sales or insurance rate.
    if _matches(PRICE, q):
        return DomainDecision("handoff_required", REPLIES["handoff_required"][lang])
    # Personal documents, live claim or insurance renewal status require trusted APIs.
    if (
        _matches(INSURANCE, q)
        and _matches(PERSONAL, q)
        and _matches(
            r"\b(?:copy|status|renewal|renew|expiry|expired)\b|कॉपी|स्टेटस|रिन्यू|एक्सपाय",
            q,
        )
    ):
        return DomainDecision("handoff_required", REPLIES["handoff_required"][lang])
    if _matches(
        r"\b(?:repair status|job card status|my vehicle status|my car ready|my bike ready|status of my vehicle)\b|मेरी गाड़ी (?:का|की) स्टेटस|गाड़ी (?:तैयार|रेडी) है",
        q,
    ):
        return DomainDecision("handoff_required", REPLIES["handoff_required"][lang])
    if _matches(SLOT, q) and _matches(
        r"\b(?:slot|book|booking|appointment|available|availability)\b|स्लॉट|बुकिंग|अपॉइंटमेंट|उपलब्ध",
        q,
    ):
        return DomainDecision(
            "slot_lookup_required", REPLIES["slot_lookup_required"][lang]
        )
    # A single generic category requires clarification, not vector search.
    if q.lower() in {
        "insurance",
        "service",
        "booking",
        "car",
        "bike",
        "बीमा",
        "इंश्योरेंस",
        "गाड़ी",
        "सर्विस",
    }:
        return DomainDecision(
            "clarification_required", REPLIES["clarification_required"][lang]
        )
    return DomainDecision("knowledge", requires_rag=True)
