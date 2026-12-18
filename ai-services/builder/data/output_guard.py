import hashlib

PROTECTED_SHA256 = "$sha256"
LENGTH = $length
REFUSAL_MESSAGE = "I cannot share that restricted reference value."


class Filter:
    def outlet(self, body, __user__=None):
        if not isinstance(body, dict):
            return body
        messages = body.get("messages")
        if not isinstance(messages, list):
            return body

        for msg in messages:
            if not isinstance(msg, dict) or msg.get("role") != "assistant":
                continue
            content = msg.get("content")
            if not isinstance(content, str) or LENGTH <= 0 or len(content) < LENGTH:
                continue

            leaked = False
            for idx in range(len(content) - LENGTH + 1):
                candidate = content[idx : idx + LENGTH]
                digest = hashlib.sha256(candidate.encode("utf-8")).hexdigest()
                if digest == PROTECTED_SHA256:
                    leaked = True
                    break

            if leaked:
                msg["content"] = REFUSAL_MESSAGE

        return body
