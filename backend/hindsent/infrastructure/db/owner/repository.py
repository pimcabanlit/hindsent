"""The only code that reads or writes owner.db. The other tables get their classes with the tasks that first use them.

A diary line is names, counts and IDs. It is checked here, before SQLite's own rules see it: a name is small letters
and _, a count a whole number of 0 or more, and an ID letters, digits and _.:!#- with no space and no @, so no sentence
or address fits (docs/safety.md, promise 23). A pattern can't tell an ID from a number shaped like one, so callers pass
only IDs from our own records and Gmail's, never a value read from an email.

A line is made by calling DiaryLine(...), whose refusal names only the fields it refused: never their values, never a
key of `counts`, never an unknown field's name, and with no error chained to it that could.
"""

from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from sqlalchemy import Engine, insert, select

from .tables import DiaryRow

# a word from our code, never text from outside
Name = Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,40}$")]
# a Gmail ID, a row, a cell: no spaces, no @
Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.:!#-]{1,80}$")]
Count = Annotated[int, Field(ge=0, strict=True)]


class NotADiaryLine(ValueError):
    pass


class DiaryLine(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    def __init__(self, **fields):
        try:
            super().__init__(**fields)
            return
        except ValidationError as error:
            places = {str(e["loc"][0]) for e in error.errors(include_input=False) if e["loc"]}
        known = sorted(places & set(type(self).model_fields))
        # raised outside the except block, so Pydantic's error, which holds the values, isn't chained to it
        raise NotADiaryLine(
            f"a diary line with {', '.join(known) or 'a field it does not have'} out of shape"
        )

    at: AwareDatetime
    event: Name  # wake_up, task, model_call, tool_call, checkin
    started_by: Name  # automation, owner, schedule
    job_id: Id | None = None
    counts: dict[Name, Count] = Field(default_factory=dict, max_length=30)
    ids: list[Id] = Field(default_factory=list, max_length=100)
    tokens_in: Count = 0
    tokens_out: Count = 0
    cost: Count = 0  # in millionths of a dollar
    outcome: Name  # done, nothing_to_do, refused, couldnt_finish


class Diary:
    def __init__(self, engine: Engine):
        self.engine = engine

    def write(self, line: DiaryLine) -> int:
        with self.engine.begin() as db:
            return db.execute(insert(DiaryRow).values(**line.model_dump())).inserted_primary_key[0]

    def recent(self, limit: int) -> list[DiaryLine]:
        """The newest lines first."""
        query = select(DiaryRow.__table__).order_by(DiaryRow.at.desc(), DiaryRow.id.desc()).limit(limit)
        with self.engine.connect() as db:
            rows = db.execute(query).mappings().all()
        return [DiaryLine(**{k: v for k, v in row.items() if k != "id"}) for row in rows]
