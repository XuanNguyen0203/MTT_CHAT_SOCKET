# Protocol Test Cases

## TC01 - Valid HELLO

**Input**

```text
HELLO|Quan|5000|online
```

**Expected**

```python
("Quan", 5000, "online")
```

---

## TC02 - Invalid Port

**Input**

```text
HELLO|Quan|abc|online
```

**Expected**

```python
None
```

---

## TC03 - Invalid Status

**Input**

```text
HELLO|Quan|5000|busy
```

**Expected**

```python
None
```

---

## TC04 - Send Message

**Input**

```python
send_msg("hello")
```

**Expected**

```python
("MSG", "hello")
```

---

## TC05 - Send BYE

**Input**

```python
send_bye()
```

**Expected**

```python
("BYE",)
```

---

## TC06 - File Header

**Input**

```python
send_file_header("test.txt", 123)
```

**Expected**

```python
("FILE", "test.txt", 123)
```

# UDP Discovery Test Cases

## TC07 - Valid Status

**Input**

```text
/status online
```

**Expected**

```python
True
```

---

## TC08 - Invalid Status

**Input**

```text
/status busy
```

**Expected**

```python
False
```

---

## TC09 - Peer Listing

**Input**

```text
2 peers online
```

**Expected**

```text
List sorted by name
```

---

## TC10 - Peer Timeout

**Input**

```text
Peer silent > 10 seconds
```

**Expected**

```text
Peer removed from state.peers
[*] <name> went offline
```
``*