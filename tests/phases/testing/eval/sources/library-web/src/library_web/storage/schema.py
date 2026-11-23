'''SQLAlchemy relational metadata for the library web application.'''

# @trace -> REQ-1, REQ-2, REQ-3, REQ-4, REQ-5, REQ-6, REQ-7, NFR-1

from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    text,
)

metadata = MetaData()

users = Table(
    'users',
    metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('name', String(255), nullable=False),
    Column('email', String(320), nullable=False),
    Column('role', String(32), nullable=False),
    Column('password_hash', String(255), nullable=False),
    UniqueConstraint('email', name='uq_users_email'),
    CheckConstraint("role IN ('librarian', 'member')", name='ck_users_role'),
)

books = Table(
    'books',
    metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('title', String(255), nullable=False),
    Column('author', String(255), nullable=False),
    Column('isbn', String(32), nullable=False),
    UniqueConstraint('isbn', name='uq_books_isbn'),
)

loans = Table(
    'loans',
    metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column(
        'member_id',
        Integer,
        ForeignKey('users.id', ondelete='RESTRICT'),
        nullable=False,
    ),
    Column(
        'book_id',
        Integer,
        ForeignKey('books.id', ondelete='RESTRICT'),
        nullable=False,
    ),
    Column('borrowed_on', Date, nullable=False),
    Column('due_date', Date, nullable=False),
    Column('returned_on', Date, nullable=True),
)

Index('ix_loans_member_id', loans.c.member_id)
Index('ix_loans_due_date', loans.c.due_date)
Index(
    'uq_loans_open_book',
    loans.c.book_id,
    unique=True,
    sqlite_where=text('returned_on IS NULL'),
)

sessions = Table(
    'sessions',
    metadata,
    Column('id', String(255), primary_key=True),
    Column('data', LargeBinary, nullable=False),
    Column('expiry', DateTime, nullable=False),
)

Index('ix_sessions_expiry', sessions.c.expiry)
