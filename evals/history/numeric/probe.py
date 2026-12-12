from hypragent.config import CapsConfig

try:
    CapsConfig(file_loc=True)
except ValueError:
    print("rejected")
