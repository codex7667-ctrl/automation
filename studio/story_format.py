"""Format settings for illustrated, voice-led episodes."""

STORY = "illustrated-story"


def story_channel(channel, count):
    if not 4 <= count <= 96:
        raise ValueError("Choose between 4 and 96 scenes.")
    middle = [
        "Introduce the first concrete detail",
        "Explain what changed",
        "Show its consequence",
        "Reveal the next piece of evidence",
    ]
    beats = ["Open with a question or surprising documented moment"]
    beats += [middle[i % len(middle)] for i in range(count - 2)]
    beats += ["Resolve the opening with a specific fact"]
    return {
        **channel,
        "format": STORY,
        "beats": beats,
        "voice": channel.get("voice", "M1"),
        "style": "Conversational documentary. Use specific people, places and objects, plain English, clear cause and effect, and varied sentence lengths. Each scene advances time or reveals one new fact. No requests to like or subscribe.",
        "example": "The room went quiet. The next decision belonged to the person at the console.",
    }
