"""Database setup with SQLite/MySQL-compatible SQLAlchemy metadata."""
import os
from sqlalchemy import create_engine, MetaData, Table, Column, Integer, String, Text, DateTime, func, inspect
from sqlalchemy.orm import sessionmaker

DATABASE_URL = os.getenv('DATABASE_URL', 'sqlite:///./industrial_lab.db')
connect_args = {'check_same_thread': False} if DATABASE_URL.startswith('sqlite') else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
metadata = MetaData()
experiments = Table(
    'experiments', metadata,
    Column('id', Integer, primary_key=True, autoincrement=True),
    Column('dataset_id', String(64), nullable=False), Column('dataset_name', String(512), nullable=False),
    Column('dataset_type', String(64)), Column('target', String(512)), Column('model', String(128), nullable=False),
    Column('task_type', String(32), nullable=False), Column('parameters', Text, nullable=False),
    Column('metrics', Text, nullable=False), Column('confusion_matrix', Text), Column('feature_importance', Text),
    Column('train_rows', Integer), Column('test_rows', Integer), Column('prediction_summary', Text),
    Column('config', Text), Column('created_at', DateTime, server_default=func.current_timestamp())
)
datasets = Table(
    'datasets', metadata,
    Column('dataset_id', String(64), primary_key=True), Column('name', String(512), nullable=False),
    Column('path', Text, nullable=False), Column('row_count', Integer), Column('columns_json', Text),
    Column('created_at', DateTime, server_default=func.current_timestamp())
)

def init_db():
    metadata.create_all(engine)
    # Upgrade databases created by earlier versions without deleting existing results.
    existing = {c['name'] for c in inspect(engine).get_columns('experiments')}
    upgrades = {'train_rows':'INTEGER', 'test_rows':'INTEGER', 'prediction_summary':'TEXT', 'config':'TEXT'}
    with engine.begin() as conn:
        for name, sql_type in upgrades.items():
            if name not in existing:
                conn.exec_driver_sql(f'ALTER TABLE experiments ADD COLUMN {name} {sql_type}')
