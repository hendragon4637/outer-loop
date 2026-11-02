def retry(times):
    def deco(fn):
        def wrapper(*a, **k):
            last = None
            for _ in range(times - 1):
                try:
                    return fn(*a, **k)
                except BaseException as e:
                    last = e
            raise last
        return wrapper
    return deco
