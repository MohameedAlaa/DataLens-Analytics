import zipfile

zip_path = "data/raw/Bike-Sharing-Dataset.zip"
with zipfile.ZipFile(zip_path, 'r') as z:
    readme = z.read("Readme.txt").decode('utf-8', errors='ignore')
    capture = False
    for line in readme.splitlines():
        if "weathersit" in line:
            capture = True
        if capture:
            print(line)
            if "temp :" in line:
                break
