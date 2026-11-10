"""In-app assistant (chatbot).

Level 1 (this package, no LLM): the question is matched to one of a fixed set
of intents, names / months / invoice numbers are picked out of it, and the
answer is built from the business's own data with a template. Questions it
isn't sure about get a short "didn't understand" reply with the closest
options (Level 3). Level 2 (an LLM that only maps a question to an intent)
comes in a later phase and plugs into `engine.answer`.

Nothing here writes data: every intent only reads.
"""
