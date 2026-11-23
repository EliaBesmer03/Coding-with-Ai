'''Initial relational schema for accounts, books, loans, and sessions.'''

# @trace -> NFR-1, UC-1, UC-2, UC-3, UC-4, UC-5, UC-6, UC-7

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0001_initial'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'users',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('email', sa.String(length=320), nullable=False),
        sa.Column('role', sa.String(length=32), nullable=False),
        sa.Column('password_hash', sa.String(length=255), nullable=False),
        sa.UniqueConstraint('email', name='uq_users_email'),
        sa.CheckConstraint("role IN ('librarian', 'member')", name='ck_users_role'),
    )

    op.create_table(
        'books',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('author', sa.String(length=255), nullable=False),
        sa.Column('isbn', sa.String(length=32), nullable=False),
        sa.UniqueConstraint('isbn', name='uq_books_isbn'),
    )

    op.create_table(
        'loans',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            'member_id',
            sa.Integer(),
            sa.ForeignKey('users.id', ondelete='RESTRICT'),
            nullable=False,
        ),
        sa.Column(
            'book_id',
            sa.Integer(),
            sa.ForeignKey('books.id', ondelete='RESTRICT'),
            nullable=False,
        ),
        sa.Column('borrowed_on', sa.Date(), nullable=False),
        sa.Column('due_date', sa.Date(), nullable=False),
        sa.Column('returned_on', sa.Date(), nullable=True),
    )
    op.create_index('ix_loans_member_id', 'loans', ['member_id'])
    op.create_index('ix_loans_due_date', 'loans', ['due_date'])
    op.create_index(
        'uq_loans_open_book',
        'loans',
        ['book_id'],
        unique=True,
        sqlite_where=sa.text('returned_on IS NULL'),
    )

    op.create_table(
        'sessions',
        sa.Column('id', sa.String(length=255), primary_key=True),
        sa.Column('data', sa.LargeBinary(), nullable=False),
        sa.Column('expiry', sa.DateTime(), nullable=False),
    )
    op.create_index('ix_sessions_expiry', 'sessions', ['expiry'])


def downgrade() -> None:
    op.drop_index('ix_sessions_expiry', table_name='sessions')
    op.drop_table('sessions')
    op.drop_index('uq_loans_open_book', table_name='loans')
    op.drop_index('ix_loans_due_date', table_name='loans')
    op.drop_index('ix_loans_member_id', table_name='loans')
    op.drop_table('loans')
    op.drop_table('books')
    op.drop_table('users')
