"""Customer-review text analysis (no Django imports, so it is easy to test).

* review_keywords  - most frequent single words (regex tokenising + Counter)
* review_phrases   - most frequent two-word phrases such as "battery life"
* sentiment_*      - simple lexicon-based positive / neutral / negative score
"""
import re
from collections import Counter

# Filler words only. Opinion words such as "good" and "great" are deliberately
# NOT listed here, because they are exactly what a keyword report should show.
STOP_WORDS = set(
    "a an the and or but if then with for to of in on at by from is are was were be been being "
    "this that it its as i we you your our they them their very so too not have has had my me us "
    "product products item items really just more most can will would about after before when "
    "what which who how also than there here".split()
)

WORD_RE = re.compile(r"[a-zA-Z][a-zA-Z']{2,}")
SENTIMENT_WORD_RE = re.compile(r"[a-zA-Z']+")
CLAUSE_SPLIT_RE = re.compile(r"[.!?,;:\n]+")

POSITIVE_WORDS = set(
    "good great nice excellent love loved lovely amazing awesome perfect comfortable clear premium "
    "elegant beautiful sturdy solid useful easy simple clean fast reliable happy recommend recommended "
    "versatile secure neat bright compact stylish worth impressive smooth".split()
)
NEGATIVE_WORDS = set(
    "bad poor terrible awful broken broke cheap flimsy uncomfortable slow disappointing disappointed "
    "worst hate hated useless faulty defective noisy loose difficult hard overpriced damaged late "
    "fragile weak".split()
)
NEGATIONS = {"not", "no", "never", "isn't", "wasn't", "don't", "doesn't", "didn't", "can't", "cannot", "won't", "hardly"}


def review_keywords(texts, limit=12):
    """Return [(word, count), ...] for the most frequent non-filler words."""
    words = []
    for text in texts:
        words.extend(WORD_RE.findall((text or "").lower()))
    counts = Counter(word for word in words if word not in STOP_WORDS)
    return counts.most_common(limit)


def review_phrases(texts, limit=8, min_count=2):
    """Return the most frequent adjacent word pairs (bigrams) used at least min_count times.

    Text is split at punctuation first so pairs never run across sentences, and a pair is
    kept only when neither word is a filler word.
    """
    counts = Counter()
    for text in texts:
        for clause in CLAUSE_SPLIT_RE.split((text or "").lower()):
            words = WORD_RE.findall(clause)
            for first, second in zip(words, words[1:]):
                if first in STOP_WORDS or second in STOP_WORDS:
                    continue
                counts[f"{first} {second}"] += 1
    return [(phrase, count) for phrase, count in counts.most_common() if count >= min_count][:limit]


def sentiment_score(text):
    """+1 for each positive word, -1 for each negative one; a preceding 'not' flips the sign."""
    words = SENTIMENT_WORD_RE.findall((text or "").lower())
    score = 0
    for index, word in enumerate(words):
        value = 1 if word in POSITIVE_WORDS else -1 if word in NEGATIVE_WORDS else 0
        if value and index > 0 and words[index - 1] in NEGATIONS:
            value = -value
        score += value
    return score


def sentiment_label(score):
    return "positive" if score > 0 else "negative" if score < 0 else "neutral"


def sentiment_summary(texts):
    """Count positive / neutral / negative reviews and give whole-number percentages."""
    counts = Counter(sentiment_label(sentiment_score(text)) for text in texts)
    total = sum(counts.values())
    positive, negative, neutral = counts["positive"], counts["negative"], counts["neutral"]
    positive_pct = round(100 * positive / total) if total else 0
    negative_pct = round(100 * negative / total) if total else 0
    return {
        "total": total,
        "positive": positive,
        "neutral": neutral,
        "negative": negative,
        "positive_pct": positive_pct,
        "negative_pct": negative_pct,
        "neutral_pct": max(0, 100 - positive_pct - negative_pct) if total else 0,
    }
