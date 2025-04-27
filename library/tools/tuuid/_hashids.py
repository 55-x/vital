"""
MIT License

Copyright (c) 2012–2014 Ivan Akimov, David Aurelio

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

Original repository: https://github.com/davidaurelio/hashids-python
"""

import warnings
from functools import wraps
from math import ceil

__version__ = "1.3.1"

RATIO_SEPARATORS = 3.5
RATIO_GUARDS = 12
StrType = str


def _is_str(candidate):
    """Checks if a value is a string."""
    return isinstance(candidate, StrType)


def _is_uint(number):
    """Checks if a number is a non-negative integer."""
    try:
        return number == int(number) and number >= 0
    except ValueError:
        return False


def _split(string, splitters):
    """Splits a string into parts at multiple delimiters."""
    part = ""
    for character in string:
        if character in splitters:
            yield part
            part = ""
        else:
            part += character
    yield part


def _hash(number, alphabet):
    """Hashes a number using the specified alphabet."""
    hashed = ""
    len_alphabet = len(alphabet)
    while number:
        hashed = alphabet[number % len_alphabet] + hashed
        number //= len_alphabet
    return hashed


def _unhash(hashed, alphabet):
    """Restores a number from the hashed string using the alphabet."""
    number = 0
    len_alphabet = len(alphabet)
    for character in hashed:
        position = alphabet.index(character)
        number = number * len_alphabet + position
    return number


def _reorder(string, salt):
    """Reorders a string based on a salt value."""
    if not salt:
        return string

    string = list(string)
    index, integer_sum = 0, 0
    for i in range(len(string) - 1, 0, -1):
        integer = ord(salt[index])
        integer_sum += integer
        j = (integer + index + integer_sum) % i
        string[i], string[j] = string[j], string[i]
        index = (index + 1) % len(salt)
    
    return "".join(string)


def _index_from_ratio(dividend, divisor):
    """Returns the ceiling value of the ratio of two numbers."""
    return int(ceil(dividend / divisor))


def _ensure_length(encoded, min_length, alphabet, guards, values_hash):
    """Ensures the hash has a minimum length, adding guards if needed."""
    len_guards = len(guards)
    guard_index = (values_hash + ord(encoded[0])) % len_guards
    encoded = guards[guard_index] + encoded

    if len(encoded) < min_length:
        guard_index = (values_hash + ord(encoded[2])) % len_guards
        encoded += guards[guard_index]

    split_at = len(alphabet) // 2
    while len(encoded) < min_length:
        alphabet = _reorder(alphabet, alphabet)
        encoded = alphabet[split_at:] + encoded + alphabet[:split_at]
        excess = len(encoded) - min_length
        if excess > 0:
            from_index = excess // 2
            encoded = encoded[from_index : from_index + min_length]

    return encoded


def _encode(values, salt, min_length, alphabet, separators, guards):
    """Encodes values into a hash string."""
    len_alphabet = len(alphabet)
    values_hash = sum(x % (i + 100) for i, x in enumerate(values))
    encoded = lottery = alphabet[values_hash % len_alphabet]

    for i, value in enumerate(values):
        alphabet_salt = (lottery + salt + alphabet)[:len_alphabet]
        alphabet = _reorder(alphabet, alphabet_salt)
        last = _hash(value, alphabet)
        encoded += last
        value %= ord(last[0]) + i
        encoded += separators[value % len(separators)]

    encoded = encoded[:-1]  # Remove last separator
    return encoded if len(encoded) >= min_length else _ensure_length(encoded, min_length, alphabet, guards, values_hash)


def _decode(hashid, salt, alphabet, separators, guards):
    """Decodes a hashid back into original values."""
    parts = tuple(_split(hashid, guards))
    hashid = parts[1] if 2 <= len(parts) <= 3 else parts[0]

    if not hashid:
        return

    lottery_char = hashid[0]
    hashid = hashid[1:]

    hash_parts = _split(hashid, separators)
    for part in hash_parts:
        alphabet_salt = (lottery_char + salt + alphabet)[: len(alphabet)]
        alphabet = _reorder(alphabet, alphabet_salt)
        yield _unhash(part, alphabet)


def _deprecated(func, name):
    """Decorator that warns about deprecation of a function."""
    @wraps(func)
    def with_warning(*args, **kwargs):
        warnings.warn(f"The {name} method is deprecated and will be removed in v2.*.*", DeprecationWarning)
        return func(*args, **kwargs)

    return with_warning


class Hashids:
    """Class for generating and decoding hashids."""
    ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890"

    def __init__(self, salt="", min_length=0, alphabet=ALPHABET):
        """
        Initializes a Hashids object with optional salt, minimum length, and alphabet.

        :param salt: A string used to influence the hash generation.
        :param min_length: The minimum length for the generated hash.
        :param alphabet: The characters used for generating the hash.
        """
        self._min_length = max(int(min_length), 0)
        self._salt = salt

        separators = "".join(x for x in "cfhistuCFHISTU" if x in alphabet)
        alphabet = "".join(x for i, x in enumerate(alphabet) if alphabet.index(x) == i and x not in separators)

        len_alphabet, len_separators = len(alphabet), len(separators)
        if len_alphabet + len_separators < 16:
            raise ValueError("Alphabet must contain at least 16 unique characters.")

        separators = _reorder(separators, salt)

        min_separators = _index_from_ratio(len_alphabet, RATIO_SEPARATORS)

        number_of_missing_separators = min_separators - len_separators
        if number_of_missing_separators > 0:
            separators += alphabet[:number_of_missing_separators]
            alphabet = alphabet[number_of_missing_separators:]

        alphabet = _reorder(alphabet, salt)
        num_guards = _index_from_ratio(len_alphabet, RATIO_GUARDS)
        if len_alphabet < 3:
            guards = separators[:num_guards]
            separators = separators[num_guards:]
        else:
            guards = alphabet[:num_guards]
            alphabet = alphabet[num_guards:]

        self._alphabet = alphabet
        self._guards = guards
        self._separators = separators

        # Support for old API
        self.decrypt = _deprecated(self.decode, "decrypt")
        self.encrypt = _deprecated(self.encode, "encrypt")

    def encode(self, *values):
        """Encodes values into a hashid.

        :param values: The values to be encoded into a hashid.
        :return: The resulting hashid string.
        """
        if not (values and all(_is_uint(x) for x in values)):
            return ""
        return _encode(values, self._salt, self._min_length, self._alphabet, self._separators, self._guards)

    def decode(self, hashid):
        """Decodes a hashid back into a tuple of numbers.

        :param hashid: The hashid to decode.
        :return: A tuple of decoded values.
        """
        if not hashid or not _is_str(hashid):
            return ()
        try:
            numbers = tuple(_decode(hashid, self._salt, self._alphabet, self._separators, self._guards))
            return numbers if hashid == self.encode(*numbers) else ()
        except ValueError:
            return ()

    def encode_hex(self, hex_str):
        """Converts a hexadecimal string (e.g., MongoDB id) to a hashid.

        :param hex_str: The hexadecimal string to encode.
        :return: The corresponding hashid.
        """
        numbers = (int(f"1{hex_str[i:i+12]}", 16) for i in range(0, len(hex_str), 12))
        try:
            return self.encode(*numbers)
        except ValueError:
            return ""

    def decode_hex(self, hashid):
        """Restores a hexadecimal string from a hashid.

        :param hashid: The hashid to decode.
        :return: The restored hexadecimal string.
        """
        return "".join(("%x" % x)[1:] for x in self.decode(hashid))
