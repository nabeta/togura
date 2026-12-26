"""時間のかかる処理の進捗状況の表示"""

import logging
import sys
from collections.abc import Callable, Generator, Iterator, Sequence
from contextlib import contextmanager
from typing import Self, TypeVar

from rich.cells import cell_len, set_cell_size
from rich.console import Console
from rich.file_proxy import FileProxy
from rich.progress import (
    BarColumn,
    Progress,
    ProgressColumn,
    Task,
    TextColumn,
    TimeRemainingColumn,
)
from rich.text import Text

T = TypeVar("T")

BAR_WIDTH = 16
# 処理中の項目の名前以外の表示に必要な幅
RESERVED_WIDTH = 70


class CountColumn(ProgressColumn):
    """処理した件数。件数のない処理では何も表示しない"""

    def render(self, task: Task) -> Text:
        if not task.fields["counted"]:
            return Text("")
        return Text(f"{task.completed:.0f}/{task.total:.0f}")


class MessageStream(FileProxy):
    """進捗状況の表示中に、メッセージを表示の上に出力するための、標準出力・標準エラー出力の代わり

    typer.echo は、encoding が None の場合や、Windowsで buffer がある場合に、元の出力先に直接
    出力して表示が崩れるため、これらの属性を設定する
    """

    encoding = "utf-8"
    errors = "replace"
    buffer = None


class ProgressDisplay:
    """進捗状況を標準エラー出力に表示する

    with 文で使用する。標準エラー出力が端末ではない場合（ファイルへの保存やCIなど）は、何も表示しない。
    処理が例外で終了した場合は、エラーが最後に表示されるように、進捗状況の表示を消去する
    """

    def __init__(self, console: Console | None = None):
        if console is None:
            # 長いメッセージの途中に改行を入れない
            console = Console(stderr=True, soft_wrap=True)
            # 環境変数 FORCE_COLOR などが設定されていても、端末以外には表示しない
            self.active = sys.stderr.isatty() and console.is_interactive
        else:
            self.active = console.is_interactive
        self._console = console
        self._stdout = sys.stdout
        self._stderr = sys.stderr
        self._handlers: list[logging.StreamHandler] = []
        self._progress = Progress(
            TextColumn("{task.description}", markup=False),
            BarColumn(bar_width=BAR_WIDTH),
            CountColumn(),
            TimeRemainingColumn(),
            TextColumn("{task.fields[current]}", markup=False),
            console=console,
            # rich による置き換えの代わりに、MessageStream を使用する
            redirect_stdout=False,
            redirect_stderr=False,
            disable=not self.active,
        )

    def __enter__(self) -> Self:
        if not self.active:
            return self
        self._stdout, self._stderr = sys.stdout, sys.stderr
        # 標準出力をファイルに保存している場合は、メッセージを端末に出力しない
        if self._stdout.isatty():
            sys.stdout = MessageStream(self._console, self._stdout)
        sys.stderr = MessageStream(self._console, self._stderr)
        # ログが進捗状況の表示に重ならないよう、表示の上に出力する
        for handler in logging.getLogger().handlers:
            if (
                isinstance(handler, logging.StreamHandler)
                and handler.stream is self._stderr
            ):
                self._handlers.append(handler)
                handler.setStream(sys.stderr)
        self._progress.start()
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        if not self.active:
            return
        self._progress.live.transient = exc_type is not None
        try:
            self._progress.stop()
        finally:
            for handler in self._handlers:
                handler.setStream(self._stderr)
            self._handlers.clear()
            sys.stdout, sys.stderr = self._stdout, self._stderr

    def track(
        self,
        items: Sequence[T],
        description: str,
        name: Callable[[T], str] = lambda item: "",
    ) -> Iterator[T]:
        """items の要素を順に返し、処理した件数を表示する。name は、処理中の要素の名前を返す関数"""
        if not self.active:
            yield from items
            return
        task_id = self._progress.add_task(
            description, total=len(items), counted=True, current=""
        )
        for item in items:
            self._progress.update(task_id, current=self._shorten(name(item)))
            yield item
            self._progress.advance(task_id)
        self._progress.update(task_id, current="")

    @contextmanager
    def step(self, description: str) -> Generator[None, None, None]:
        """件数のない処理を表示する"""
        if not self.active:
            yield
            return
        task_id = self._progress.add_task(
            description, total=None, counted=False, current=""
        )
        yield
        self._progress.update(task_id, total=1, completed=1)

    def _shorten(self, name: str) -> str:
        """名前が端末の幅に収まらない場合は、後ろを省略する"""
        width = max(0, self._console.width - RESERVED_WIDTH)
        if cell_len(name) <= width:
            return name
        return set_cell_size(name, width - 1) + "…" if width > 1 else ""
