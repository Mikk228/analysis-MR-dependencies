import sqlite3
import config.settings


connection = sqlite3.connect(config.settings.db_path)



try:
    rows = connection.execute("SELECT id FROM merge_requests")
    for row in rows:
        print(row[0])
        
finally:
    connection.close()