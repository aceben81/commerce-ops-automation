from typing import Protocol


class Notifier(Protocol):
    def send(self, text: str) -> None: ...


class ConsoleNotifier:
    """웹훅 URL이 없을 때(로컬·테스트) 기본값. 보낸 메시지를 모아 둔다."""

    def __init__(self):
        self.sent: list[str] = []

    def send(self, text: str) -> None:
        self.sent.append(text)
        print(text)
