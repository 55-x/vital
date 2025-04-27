"""
MIT License

Copyright (c) 2022 Montel Edwards

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

import threading
import time
from datetime import datetime
from typing import Optional, Union
from ._hashids import Hashids


# Initialize a Hashids instance
_hashids = Hashids()
_ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890"

# Lock to ensure thread-safety when generating tuuids
_tuuid_lock = threading.Lock()


def from_datetime(dt: datetime) -> str:
    """Generate a unique identifier (tuuid) from a datetime object.

    Args:
        dt (datetime): The datetime object to convert.

    Returns:
        str: The generated tuuid.
    """
    return _hashids.decode(int(dt.timestamp()))


def from_timestamp(timestamp: Union[float, int]) -> str:
    """Generate a unique identifier (tuuid) from a Unix timestamp.

    Args:
        timestamp (Union[float, int]): The timestamp to convert.

    Returns:
        str: The generated tuuid.
    """
    return _hashids.decode(int(timestamp))


def tuuid() -> str:
    """Generate a timestamp-based unique identifier (tuuid).

    This function uses a mutex to ensure thread-safety and uniqueness of the hash.

    Returns:
        str: The generated tuuid.
    """
    with _tuuid_lock:
        return _hashids.encode(time.time_ns())


def decode(tuuid: str, return_type: Optional[str] = "date") -> Union[datetime, int]:
    """Decode a tuuid back to a timestamp or datetime object.

    Args:
        tuuid (str): The tuuid to decode.
        return_type (Optional[str], optional): The type of the result. 
            Options are 'date' (default) for a datetime object, 
            or 'ts' for a Unix timestamp.

    Returns:
        Union[datetime, int]: The decoded result, either a datetime object or a Unix timestamp.
    """
    decoded_hashid = _hashids.decode(tuuid)[0]
    timestamp_seconds = decoded_hashid / 1_000_000_000  # Convert nanoseconds to seconds

    timestamp = int(timestamp_seconds)
    
    if return_type == "date":
        return datetime.fromtimestamp(timestamp)
    
    if return_type in ("ts", "timestamp"):
        return timestamp
    
    raise ValueError("Invalid return_type. Expected 'date' or 'ts'.")