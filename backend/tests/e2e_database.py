"""Creates the empty database the browser tests use, and prints its URL."""

from conftest import TEST_DB, recreate_database

if __name__ == "__main__":
    print(recreate_database(f"{TEST_DB}_e2e"))
